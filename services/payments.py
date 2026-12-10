import json
import secrets
from datetime import timedelta

from flask import current_app
from sqlalchemy.exc import IntegrityError

from models import db, Booking, Payment, WebhookEvent, utcnow
from services.booking import BookingError, transition

MAX_PAYMENT_ATTEMPTS = 3


class WebhookRejected(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


def start_payment(user_id, booking_id):
    """Begin (or resume) a payment for a held booking. Returns the provider ref."""
    try:
        booking = (Booking.query.filter_by(id=booking_id, user_id=user_id)
                   .with_for_update().first())
        if booking is None:
            raise BookingError("Booking not found.")

        now = utcnow()
        if booking.status != "HELD" or booking.hold_expires_at <= now:
            raise BookingError("This hold has expired. Please choose your seats again.")

        payment = (Payment.query
                   .filter_by(booking_id=booking.id, status="PENDING")
                   .order_by(Payment.id.desc()).first())
        if payment is None:
            attempts = Payment.query.filter_by(booking_id=booking.id).count()
            if attempts >= MAX_PAYMENT_ATTEMPTS:
                raise BookingError("Too many payment attempts for this booking.")

            payment = Payment(booking_id=booking.id,
                              provider_ref="pay_" + secrets.token_hex(12),
                              amount_paise=booking.total_paise,
                              status="PENDING")
            db.session.add(payment)

            # Give the user time to finish paying before the hold runs out.
            grace = now + timedelta(minutes=current_app.config["PAYMENT_GRACE_MINUTES"])
            if grace > booking.hold_expires_at:
                booking.hold_expires_at = grace

        db.session.commit()
        return payment.provider_ref

    except BookingError:
        db.session.rollback()
        raise
    except Exception:
        db.session.rollback()
        raise


def apply_webhook(event):
    """Apply one verified webhook. Safe to call again with the same event."""
    event_id = event.get("event_id")
    kind = event.get("type")
    provider_ref = event.get("provider_ref")
    amount = event.get("amount_paise")

    if not event_id or not kind or not provider_ref or not isinstance(amount, int):
        raise WebhookRejected("Missing or invalid fields.", 400)
    if kind not in ("payment.succeeded", "payment.failed"):
        raise WebhookRejected("Unknown event type.", 400)

    # Idempotency: record the event id first. A repeat violates the UNIQUE constraint.
    try:
        db.session.add(WebhookEvent(event_id=event_id, payload=json.dumps(event)))
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return "duplicate"

    try:
        payment = (Payment.query.filter_by(provider_ref=provider_ref)
                   .with_for_update().first())
        if payment is None:
            raise WebhookRejected("Unknown payment.", 404)
        if amount != payment.amount_paise:
            raise WebhookRejected("Amount does not match the payment.", 400)

        booking = (Booking.query.filter_by(id=payment.booking_id)
                   .with_for_update().first())

        if payment.status != "PENDING":
            result = "ignored"                    # an earlier event already settled it
        elif kind == "payment.failed":
            payment.status = "FAILED"
            result = "payment_failed"
        elif booking.status == "HELD":
            payment.status = "SUCCEEDED"
            transition(booking, "PAID")
            transition(booking, "CONFIRMED")
            result = "confirmed"
        else:
            # Paid, but the seats were already released: the money must go back.
            payment.status = "REFUND_DUE"
            result = "refund_due"

        db.session.commit()
        return result

    except Exception:
        db.session.rollback()       # also forgets the event id, so a retry works
        raise