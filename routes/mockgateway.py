import json
import secrets
import time

import requests
from flask import (Blueprint, render_template, request, redirect, url_for,
                   flash, abort, current_app)
from flask_login import login_required, current_user

from models import Payment, Booking
from webhook_security import sign

mockgateway = Blueprint("mockgateway", __name__)


def _own_payment(provider_ref):
    payment = Payment.query.filter_by(provider_ref=provider_ref).first_or_404()
    booking = Booking.query.filter_by(
        id=payment.booking_id, user_id=current_user.id).first_or_404()
    return payment, booking


def _send_webhook(event):
    """Sign the event and POST it to the app, like a real gateway would."""
    body = json.dumps(event, separators=(",", ":")).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = sign(current_app.config["WEBHOOK_SECRET"], timestamp, body)
    return requests.post(
        current_app.config["WEBHOOK_URL"],
        data=body,
        headers={"Content-Type": "application/json",
                 "X-Timestamp": timestamp,
                 "X-Signature": signature},
        timeout=10,
    )


@mockgateway.route("/mockpay/checkout/<provider_ref>")
@login_required
def checkout(provider_ref):
    payment, booking = _own_payment(provider_ref)
    return render_template("mock_checkout.html", payment=payment, booking=booking)


@mockgateway.route("/mockpay/complete/<provider_ref>", methods=["POST"])
@login_required
def complete(provider_ref):
    payment, booking = _own_payment(provider_ref)

    outcome = request.form.get("outcome")
    if outcome not in ("success", "success_twice", "failed"):
        abort(400)

    event = {
        "event_id": "evt_" + secrets.token_hex(12),
        "type": "payment.failed" if outcome == "failed" else "payment.succeeded",
        "provider_ref": payment.provider_ref,
        "amount_paise": payment.amount_paise,
    }

    deliveries = 2 if outcome == "success_twice" else 1     # same event id both times
    try:
        for _ in range(deliveries):
            _send_webhook(event)
    except requests.RequestException:
        flash("The payment provider could not reach SeatLock. "
              "It will retry; check your booking shortly.", "error")

    return redirect(url_for("bookings.detail", booking_id=booking.id))