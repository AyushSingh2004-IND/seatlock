import string
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, abort)
from flask_login import login_required, current_user
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import (db, User, Event, Seat, Booking, BookingSeat, Payment,
                    AuditLog, utcnow)

admin = Blueprint("admin", __name__, url_prefix="/admin")

MAX_ROWS = 26                 # rows are labelled A-Z
MAX_SEATS_PER_ROW = 30
MAX_PRICE_RUPEES = 100000
PAGE_SIZE = 25
BOOKING_STATUSES = ["HELD", "PAID", "CONFIRMED", "EXPIRED", "CANCELLED"]


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user.role != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def record_audit(action, details=""):
    """Queue an audit row. The caller's commit saves it with the change itself."""
    db.session.add(AuditLog(admin_id=current_user.id, action=action,
                            details=details[:255]))


def parse_int(value, label, low, high):
    try:
        number = int((value or "").strip())
    except ValueError:
        raise ValueError(f"{label} must be a whole number.")
    if not low <= number <= high:
        raise ValueError(f"{label} must be between {low} and {high}.")
    return number


def parse_money(value, label):
    """Turn rupees typed by a person into whole paise, without float errors."""
    try:
        amount = Decimal((value or "").strip())
    except InvalidOperation:
        raise ValueError(f"{label} must be a number.")
    if not amount.is_finite() or amount <= 0 or amount > MAX_PRICE_RUPEES:
        raise ValueError(f"{label} must be more than 0 and at most {MAX_PRICE_RUPEES:,}.")
    return int((amount * 100).to_integral_value())


@admin.route("/")
@login_required
@admin_required
def dashboard():
    status_counts = dict(db.session.query(Booking.status, func.count(Booking.id))
                         .group_by(Booking.status).all())
    revenue = db.session.query(func.coalesce(func.sum(Booking.total_paise), 0)) \
        .filter(Booking.status == "CONFIRMED").scalar()
    seats_total = Seat.query.count()
    seats_sold = (db.session.query(func.count(BookingSeat.id))
                  .join(Booking, Booking.id == BookingSeat.booking_id)
                  .filter(Booking.status == "CONFIRMED",
                          BookingSeat.active_seat_id.isnot(None)).scalar())
    refund_count, refund_amount = (
        db.session.query(func.count(Payment.id),
                         func.coalesce(func.sum(Payment.amount_paise), 0))
        .filter(Payment.status == "REFUND_DUE").one())

    stats = {
        "revenue": int(revenue),
        "seats_sold": seats_sold,
        "seats_total": seats_total,
        "events": Event.query.count(),
        "users": User.query.count(),
        "refund_count": refund_count,
        "refund_amount": int(refund_amount),
    }
    return render_template("admin/dashboard.html", stats=stats,
                           status_counts=status_counts, statuses=BOOKING_STATUSES)


@admin.route("/events")
@login_required
@admin_required
def events():
    all_events = Event.query.order_by(Event.starts_at.desc()).all()
    seat_counts = dict(db.session.query(Seat.event_id, func.count(Seat.id))
                       .group_by(Seat.event_id).all())
    sold_counts = dict(
        db.session.query(Seat.event_id, func.count(BookingSeat.id))
        .join(BookingSeat, BookingSeat.seat_id == Seat.id)
        .join(Booking, Booking.id == BookingSeat.booking_id)
        .filter(Booking.status == "CONFIRMED", BookingSeat.active_seat_id.isnot(None))
        .group_by(Seat.event_id).all())
    booking_counts = dict(db.session.query(Booking.event_id, func.count(Booking.id))
                          .group_by(Booking.event_id).all())
    return render_template("admin/events.html", events=all_events,
                           seat_counts=seat_counts, sold_counts=sold_counts,
                           booking_counts=booking_counts)


@admin.route("/events/new", methods=["GET", "POST"])
@login_required
@admin_required
def new_event():
    if request.method == "POST":
        form = request.form
        try:
            name = form.get("name", "").strip()
            venue = form.get("venue", "").strip()
            description = form.get("description", "").strip()
            if not name or len(name) > 150:
                raise ValueError("Enter an event name (up to 150 characters).")
            if not venue or len(venue) > 150:
                raise ValueError("Enter a venue (up to 150 characters).")
            try:
                starts_at = datetime.strptime(form.get("starts_at", ""), "%Y-%m-%dT%H:%M")
            except ValueError:
                raise ValueError("Enter a valid start date and time.")
            if starts_at <= utcnow():
                raise ValueError("The event must start in the future (UTC).")

            rows = parse_int(form.get("rows"), "Rows", 1, MAX_ROWS)
            per_row = parse_int(form.get("per_row"), "Seats per row", 1, MAX_SEATS_PER_ROW)
            premium_rows = parse_int(form.get("premium_rows"), "Premium rows", 0, rows)
            premium_price = parse_money(form.get("premium_price"), "Premium price")
            standard_price = parse_money(form.get("standard_price"), "Standard price")
        except ValueError as error:
            flash(str(error), "error")
            return render_template("admin/event_new.html", form=form)

        event = Event(name=name, venue=venue, description=description or None,
                      starts_at=starts_at)
        db.session.add(event)
        db.session.flush()                      # assigns event.id

        for index, letter in enumerate(string.ascii_uppercase[:rows]):
            price = premium_price if index < premium_rows else standard_price
            for number in range(1, per_row + 1):
                db.session.add(Seat(event_id=event.id, label=f"{letter}{number}",
                                    price_paise=price))

        record_audit("event_created", f"{name} ({rows * per_row} seats)")
        db.session.commit()
        flash(f"Event created with {rows * per_row} seats.", "success")
        return redirect(url_for("admin.events"))

    return render_template("admin/event_new.html", form={})


@admin.route("/events/<int:event_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_event(event_id):
    event = db.get_or_404(Event, event_id)
    if Booking.query.filter_by(event_id=event.id).first():
        flash("This event has bookings and cannot be deleted.", "error")
        return redirect(url_for("admin.events"))

    name = event.name
    try:
        Seat.query.filter_by(event_id=event.id).delete()
        db.session.delete(event)
        record_audit("event_deleted", name)
        db.session.commit()
    except IntegrityError:
        # A booking arrived at the last moment; the foreign key stopped the delete.
        db.session.rollback()
        flash("A booking was just made for this event, so it was not deleted.", "error")
        return redirect(url_for("admin.events"))

    flash(f"Deleted {name}.", "success")
    return redirect(url_for("admin.events"))


@admin.route("/bookings")
@login_required
@admin_required
def bookings():
    status = request.args.get("status", "")
    page = request.args.get("page", 1, type=int)

    query = Booking.query.order_by(Booking.created_at.desc(), Booking.id.desc())
    if status in BOOKING_STATUSES:
        query = query.filter(Booking.status == status)
    else:
        status = ""

    pagination = query.paginate(page=page, per_page=PAGE_SIZE, error_out=False)
    return render_template("admin/bookings.html", pagination=pagination,
                           status=status, statuses=BOOKING_STATUSES)


@admin.route("/refunds")
@login_required
@admin_required
def refunds():
    due = (Payment.query.filter_by(status="REFUND_DUE")
           .order_by(Payment.created_at).all())
    done = (Payment.query.filter_by(status="REFUNDED")
            .order_by(Payment.id.desc()).limit(20).all())
    return render_template("admin/refunds.html", due=due, done=done)


@admin.route("/refunds/<int:payment_id>/mark-refunded", methods=["POST"])
@login_required
@admin_required
def mark_refunded(payment_id):
    payment = (Payment.query.filter_by(id=payment_id)
               .with_for_update().first_or_404())
    if payment.status != "REFUND_DUE":
        db.session.rollback()
        flash("This payment is not waiting for a refund.", "error")
        return redirect(url_for("admin.refunds"))

    payment.status = "REFUNDED"
    record_audit("refund_marked",
                 f"payment {payment.provider_ref}, {payment.amount_paise} paise")
    db.session.commit()
    flash("Marked as refunded.", "success")
    return redirect(url_for("admin.refunds"))


@admin.route("/audit")
@login_required
@admin_required
def audit_log():
    entries = (AuditLog.query
               .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
               .limit(100).all())
    return render_template("admin/audit.html", entries=entries)