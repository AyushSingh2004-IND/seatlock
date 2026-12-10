from services.booking import MAX_SEATS_PER_BOOKING
from flask import Blueprint, render_template
from models import db, Event, Seat, Booking, BookingSeat, utcnow

events = Blueprint("events", __name__)


def seat_states(event_id):
    """Work out each seat's state from the bookings that reference it."""
    rows = (db.session.query(BookingSeat.seat_id, Booking.status,
                             Booking.hold_expires_at)
            .join(Booking, Booking.id == BookingSeat.booking_id)
            .join(Seat, Seat.id == BookingSeat.seat_id)
            .filter(Seat.event_id == event_id,
                    BookingSeat.active_seat_id.isnot(None))
            .all())

    now = utcnow()
    states = {}
    for seat_id, status, expires_at in rows:
        if status in ("PAID", "CONFIRMED"):
            states[seat_id] = "booked"
        elif status == "HELD" and expires_at > now:
            states[seat_id] = "held"
        # an expired HELD booking is treated as available (lazy expiry)
    return states


@events.route("/events")
def list_events():
    upcoming = (Event.query.filter(Event.starts_at >= utcnow())
                .order_by(Event.starts_at).all())
    return render_template("events.html", events=upcoming)


@events.route("/events/<int:event_id>")
def detail(event_id):
    event = db.get_or_404(Event, event_id)
    seats = Seat.query.filter_by(event_id=event_id).all()

    rows = {}
    for seat in seats:
        rows.setdefault(seat.label[0], []).append(seat)
    for row_seats in rows.values():
        row_seats.sort(key=lambda s: int(s.label[1:]))
    rows = dict(sorted(rows.items()))

    return render_template("event_detail.html", event=event, rows=rows,
                           states=seat_states(event_id),
                           max_seats=MAX_SEATS_PER_BOOKING)