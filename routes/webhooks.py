import json

from flask import Blueprint, request, jsonify, current_app

from services.payments import apply_webhook, WebhookRejected
from webhook_security import verify_signature

webhooks = Blueprint("webhooks", __name__)


@webhooks.route("/webhooks/payments", methods=["POST"])
def receive_payment_webhook():
    body = request.get_data()                      # the exact bytes that were signed
    timestamp = request.headers.get("X-Timestamp", "")
    signature = request.headers.get("X-Signature", "")

    if not verify_signature(current_app.config["WEBHOOK_SECRET"],
                            timestamp, body, signature):
        return jsonify(error="invalid signature"), 401

    try:
        event = json.loads(body)
    except ValueError:
        return jsonify(error="invalid json"), 400
    if not isinstance(event, dict):
        return jsonify(error="invalid json"), 400

    try:
        result = apply_webhook(event)
    except WebhookRejected as error:
        return jsonify(error=str(error)), error.status_code

    return jsonify(status=result), 200