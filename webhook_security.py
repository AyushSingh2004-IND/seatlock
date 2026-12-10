import hashlib
import hmac
import time

TOLERANCE_SECONDS = 300      # reject messages older (or newer) than 5 minutes


def sign(secret, timestamp, body):
    """HMAC-SHA256 over 'timestamp.body'."""
    message = timestamp.encode("utf-8") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_signature(secret, timestamp, body, signature):
    try:
        age = abs(time.time() - int(timestamp))
    except ValueError:
        return False
    if age > TOLERANCE_SECONDS:
        return False

    expected = sign(secret, timestamp, body)
    try:
        return hmac.compare_digest(expected, signature)
    except TypeError:
        return False