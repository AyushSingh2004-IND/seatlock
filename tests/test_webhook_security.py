import time

from webhook_security import sign, verify_signature

SECRET = "test-secret"
BODY = b'{"event_id":"evt_1","type":"payment.succeeded"}'


def test_valid_signature_is_accepted():
    timestamp = str(int(time.time()))
    signature = sign(SECRET, timestamp, BODY)
    assert verify_signature(SECRET, timestamp, BODY, signature)


def test_tampered_body_is_rejected():
    timestamp = str(int(time.time()))
    signature = sign(SECRET, timestamp, BODY)
    assert not verify_signature(SECRET, timestamp, BODY + b" ", signature)


def test_wrong_secret_is_rejected():
    timestamp = str(int(time.time()))
    signature = sign("another-secret", timestamp, BODY)
    assert not verify_signature(SECRET, timestamp, BODY, signature)


def test_old_timestamp_is_rejected_even_with_a_valid_signature():
    timestamp = str(int(time.time()) - 3600)
    signature = sign(SECRET, timestamp, BODY)
    assert not verify_signature(SECRET, timestamp, BODY, signature)


def test_garbage_timestamp_is_rejected():
    assert not verify_signature(SECRET, "not-a-number", BODY, "0" * 64)


def test_non_ascii_signature_is_rejected():
    timestamp = str(int(time.time()))
    assert not verify_signature(SECRET, timestamp, BODY, "\u00e9" * 64)