from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, abort, current_app)
from flask_login import login_required, current_user
from models import db, Event, Booking, Payment
from services.booking import hold_seats, cancel_booking, BookingError
from services.payments import start_payment

bookings = Blueprint("bookings", __name__)


@bookings.route("/events/<int:event_id>/hold", methods=["POST"])
@login_required
def hold(event_id):
    event = db.get_or_404(Event, event_id)

    raw = request.form.get("seat_ids", "")
    try:
        seat_ids = [int(part) for part in raw.split(",") if part.strip()]
    except ValueError:
        abort(400)

    try:
        booking_id = hold_seats(current_user.id, event.id, seat_ids)
    except BookingError as error:
        flash(str(error), "error")
        return redirect(url_for("events.detail", event_id=event.id))

    minutes = current_app.config["HOLD_MINUTES"]
    flash(f"Seats held for {minutes} minute(s).", "success")
    return redirect(url_for("bookings.detail", booking_id=booking_id))


@bookings.route("/bookings")
@login_required
def my_bookings():
    items = (Booking.query.filter_by(user_id=current_user.id)
             .order_by(Booking.created_at.desc()).all())
    return render_template("bookings.html", bookings=items)


@bookings.route("/bookings/<int:booking_id>")
@login_required
def detail(booking_id):
    booking = Booking.query.filter_by(
        id=booking_id, user_id=current_user.id).first_or_404()
    payments = (Payment.query.filter_by(booking_id=booking.id)
                .order_by(Payment.id.desc()).all())
    return render_template("booking_detail.html", booking=booking, payments=payments)


@bookings.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@login_required
def cancel(booking_id):
    try:
        cancel_booking(current_user.id, booking_id)
        flash("Your hold was cancelled and the seats were released.", "success")
    except BookingError as error:
        flash(str(error), "error")
    return redirect(url_for("bookings.detail", booking_id=booking_id))


@bookings.route("/bookings/<int:booking_id>/pay", methods=["POST"])
@login_required
def pay(booking_id):
    try:
        provider_ref = start_payment(current_user.id, booking_id)
    except BookingError as error:
        flash(str(error), "error")
        return redirect(url_for("bookings.detail", booking_id=booking_id))
    return redirect(url_for("mockgateway.checkout", provider_ref=provider_ref))