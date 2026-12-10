import time
from datetime import timedelta

from flask import current_app
from sqlalchemy.exc import IntegrityError

from models import db, Event, Seat, Booking, BookingSeat, Payment, utcnow

MAX_SEATS_PER_BOOKING = 6

# A booking may only move forward along these paths.
ALLOWED_TRANSITIONS = {
    "HELD": {"PAID", "EXPIRED", "CANCELLED"},
    "PAID": {"CONFIRMED"},
    "CONFIRMED": set(),
    "EXPIRED": set(),
    "CANCELLED": set(),
}


class BookingError(Exception):
    """A request that cannot be completed. The message is safe to show the user."""


def _lock(query, locking):
    """Add SELECT ... FOR UPDATE when locking is switched on."""
    return query.with_for_update() if locking else query


def transition(booking, new_status):
    if new_status not in ALLOWED_TRANSITIONS[booking.status]:
        raise BookingError(f"A {booking.status} booking cannot become {new_status}.")
    booking.status = new_status


def release(booking, new_status):
    """Move a booking to a final state and free its seats."""
    transition(booking, new_status)
    for item in booking.seats:
        item.active_seat_id = None


def hold_seats(user_id, event_id, seat_ids, locking=True, _race_window=0.0):
    """Hold seats for a user. Returns the new booking id, or raises BookingError."""
    seat_ids = sorted(set(seat_ids))
    if not seat_ids:
        raise BookingError("Select at least one seat.")
    if len(seat_ids) > MAX_SEATS_PER_BOOKING:
        raise BookingError(
            f"You can book at most {MAX_SEATS_PER_BOOKING} seats at a time.")

    event = db.session.get(Event, event_id)
    if event is None or event.starts_at <= utcnow():
        raise BookingError("This event is not open for booking.")

    try:
        # 1. Lock the requested seat rows, always in id order (avoids deadlocks).
        seats = _lock(
            Seat.query.filter(Seat.id.in_(seat_ids), Seat.event_id == event_id)
            .order_by(Seat.id),
            locking,
        ).all()
        if len(seats) != len(seat_ids):
            raise BookingError("One or more selected seats do not exist.")

        # 2. Look at active bookings on those seats (a locking read sees fresh data).
        active = _lock(
            db.session.query(BookingSeat, Booking)
            .join(Booking, Booking.id == BookingSeat.booking_id)
            .filter(BookingSeat.seat_id.in_(seat_ids),
                    BookingSeat.active_seat_id.isnot(None))
            .order_by(BookingSeat.id),
            locking,
        ).all()

        now = utcnow()
        taken = []
        expired_ids = set()
        for item, booking in active:
            if booking.id in expired_ids:
                continue
            if booking.status == "HELD" and booking.hold_expires_at <= now:
                release(booking, "EXPIRED")          # lazy expiry frees these seats
                expired_ids.add(booking.id)
            else:
                taken.append(item.seat_id)

        if taken:
            labels = ", ".join(s.label for s in seats if s.id in taken)
            raise BookingError(f"Sorry, seat(s) {labels} are no longer available.")

        # Make the releases real in the database before inserting new rows.
        db.session.flush()

        if _race_window:
            time.sleep(_race_window)   # test hook: widens the gap between check and insert

        # 3. Create the booking and attach the seats.
        booking = Booking(
            user_id=user_id,
            event_id=event_id,
            status="HELD",
            total_paise=sum(s.price_paise for s in seats),
            hold_expires_at=now + timedelta(minutes=current_app.config["HOLD_MINUTES"]),
        )
        db.session.add(booking)
        db.session.flush()
        for seat in seats:
            db.session.add(BookingSeat(booking_id=booking.id, seat_id=seat.id,
                                       active_seat_id=seat.id))
        db.session.commit()
        return booking.id

    except BookingError:
        db.session.rollback()
        raise
    except IntegrityError:
        # The unique constraint caught a conflict the checks above did not.
        db.session.rollback()
        raise BookingError("Those seats were just taken by someone else. "
                           "Please choose again.")
    except Exception:
        db.session.rollback()
        raise


def cancel_booking(user_id, booking_id, locking=True):
    """Cancel a booking that is still on hold and free its seats."""
    try:
        booking = _lock(
            Booking.query.filter_by(id=booking_id, user_id=user_id), locking
        ).first()
        if booking is None:
            raise BookingError("Booking not found.")
        if booking.status != "HELD":
            raise BookingError("Only a booking that is still on hold can be cancelled.")

        pending = Payment.query.filter_by(
            booking_id=booking.id, status="PENDING").first()
        if pending:
            raise BookingError("A payment is in progress for this booking.")

        release(booking, "CANCELLED")
        db.session.commit()
    except BookingError:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        raise


def expire_holds():
    """Release every hold whose time has run out. Returns how many expired."""
    now = utcnow()
    expired = (Booking.query
               .filter(Booking.status == "HELD", Booking.hold_expires_at <= now)
               .with_for_update(skip_locked=True)
               .all())
    for booking in expired:
        release(booking, "EXPIRED")
    db.session.commit()
    return len(expired)