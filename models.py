from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()


def utcnow():
    """Current UTC time as a naive datetime (what MySQL DATETIME stores)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), default="user", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class Event(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    venue = db.Column(db.String(150), nullable=False)
    starts_at = db.Column(db.DateTime, nullable=False)
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow)
    seats = db.relationship("Seat", backref="event", lazy=True)


class Seat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    label = db.Column(db.String(10), nullable=False)          # e.g. "A1"
    price_paise = db.Column(db.Integer, nullable=False)       # money in whole paise

    __table_args__ = (
        db.UniqueConstraint("event_id", "label", name="uq_seat_event_label"),
    )


class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    event_id = db.Column(db.Integer, db.ForeignKey("event.id"), nullable=False)
    status = db.Column(db.String(12), default="HELD", nullable=False)
    total_paise = db.Column(db.Integer, nullable=False)
    hold_expires_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    user = db.relationship("User")
    event = db.relationship("Event")
    seats = db.relationship("BookingSeat", backref="booking", lazy=True)

    __table_args__ = (
        db.Index("ix_booking_status_expiry", "status", "hold_expires_at"),
    )

    @property
    def display_status(self):
        """HELD bookings whose time has run out show as EXPIRED right away."""
        if self.status == "HELD" and self.hold_expires_at <= utcnow():
            return "EXPIRED"
        return self.status


class BookingSeat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), nullable=False)
    seat_id = db.Column(db.Integer, db.ForeignKey("seat.id"), nullable=False)
    # Equals seat_id while the seat is held or booked; set to NULL when released.
    # UNIQUE means the database itself refuses two active bookings for one seat.
    active_seat_id = db.Column(db.Integer, unique=True)

    seat = db.relationship("Seat")


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("booking.id"), nullable=False)
    provider_ref = db.Column(db.String(64), unique=True, nullable=False)
    amount_paise = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(12), default="PENDING", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    booking = db.relationship("Booking")


class WebhookEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.String(64), unique=True, nullable=False)
    payload = db.Column(db.Text)
    received_at = db.Column(db.DateTime, default=utcnow)


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    action = db.Column(db.String(40), nullable=False)
    details = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=utcnow)

    admin = db.relationship("User")