"""Send a signed webhook to SeatLock by hand, for testing.

Examples:
  python tools/send_webhook.py pay_abc123 --amount 50000
  python tools/send_webhook.py pay_abc123 --amount 50000 --event-id evt_test1
  python tools/send_webhook.py pay_abc123 --amount 50000 --bad-signature
  python tools/send_webhook.py pay_abc123 --amount 50000 --old
"""
import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests
from dotenv import load_dotenv

from webhook_security import sign

load_dotenv()

parser = argparse.ArgumentParser()
parser.add_argument("provider_ref")
parser.add_argument("--amount", type=int, required=True, help="amount in paise")
parser.add_argument("--type", default="payment.succeeded",
                    choices=["payment.succeeded", "payment.failed"])
parser.add_argument("--event-id")
parser.add_argument("--bad-signature", action="store_true")
parser.add_argument("--old", action="store_true",
                    help="use a timestamp from 10 minutes ago")
args = parser.parse_args()

event = {
    "event_id": args.event_id or "evt_" + secrets.token_hex(12),
    "type": args.type,
    "provider_ref": args.provider_ref,
    "amount_paise": args.amount,
}
body = json.dumps(event, separators=(",", ":")).encode("utf-8")
timestamp = str(int(time.time()) - (600 if args.old else 0))
signature = sign(os.getenv("WEBHOOK_SECRET"), timestamp, body)
if args.bad_signature:
    signature = "0" * 64

response = requests.post(
    os.getenv("WEBHOOK_URL"),
    data=body,
    headers={"Content-Type": "application/json",
             "X-Timestamp": timestamp,
             "X-Signature": signature},
    timeout=10,
)
print(response.status_code, response.text)