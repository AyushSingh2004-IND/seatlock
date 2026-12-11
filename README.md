# SeatLock

A ticket booking system that never sells the same seat twice. Users pick seats, the system holds them for a limited time, payment is confirmed by a signed webhook, and an admin area manages events, bookings, and refunds. It was built to practice the hard parts of backend work: concurrency control, idempotent payment processing, and proving correctness with a load test.

Built by Ayush Singh Pawar.

## Highlights

- **No double booking under load.** 200 simultaneous buyers going for one seat produce exactly one booking (see [results](#concurrency-results)).
- **Layered protection:** row locks in a fixed order, plus a database `UNIQUE` constraint as the last line of defense.
- **Seat holds that expire:** a background job releases expired holds, and an expired hold never blocks a new buyer.
- **Payments confirmed by signed webhooks:** HMAC-SHA256 over timestamp and body, with replay protection and idempotent processing (a repeated webhook has no extra effect).
- **Late payments handled:** if money arrives after the seats were released, the payment is flagged for refund instead of double-selling.
- **Admin area:** create events with seat maps, browse bookings, clear refunds, and review an audit log.

## Screenshots

| | |
|---|---|
| ![Events](docs/screenshots/events.png) | ![Seat map](docs/screenshots/seat-map.png) |
| ![Booking on hold](docs/screenshots/booking-hold.png) | ![Mock payment](docs/screenshots/mock-payment.png) |
| ![Booking confirmed](docs/screenshots/booking-confirmed.png) | ![Admin overview](docs/screenshots/admin-dashboard.png) |
| ![Create event](docs/screenshots/admin-new-event.png) | ![Refunds](docs/screenshots/admin-refunds.png) |
| ![Load test without protection](docs/screenshots/load-test-naive.png) | ![Load test with SeatLock](docs/screenshots/load-test-safe.png) |

## How it works

A booking is a small state machine. It only moves forward along these paths:

```mermaid
stateDiagram-v2
    [*] --> HELD
    HELD --> PAID
    HELD --> EXPIRED
    HELD --> CANCELLED
    PAID --> CONFIRMED
```

The payment flow, from hold to confirmation:

```mermaid
sequenceDiagram
    participant U as User
    participant S as SeatLock
    participant G as Mock gateway
    U->>S: Select seats and hold
    S-->>U: Booking (HELD) with a countdown
    U->>S: Pay now
    S-->>U: Redirect to the gateway
    U->>G: Complete payment
    G->>S: Signed webhook (HMAC + timestamp)
    S->>S: Verify signature, skip duplicates, confirm booking
    S-->>U: Booking confirmed
```

The browser's return from the payment page is never trusted. Only the signed webhook can confirm a booking.

## Design decisions

- **Seat state is derived, not stored.** A seat is held or booked depending on the bookings that reference it. There is no status column that could disagree with the bookings.
- **`booking_seat.active_seat_id` is `UNIQUE`.** It equals the seat id while a seat is held or booked and becomes `NULL` when released. The database itself refuses a second active booking for the same seat, even if the application code had a bug.
- **Row locks in id order.** `SELECT ... FOR UPDATE` on the requested seats, always sorted by id, so two buyers can never wait on each other in a cycle.
- **`READ COMMITTED` isolation.** It avoids gap-lock deadlocks and always reads the latest committed data inside the critical section.
- **Lazy plus scheduled expiry.** A job runs every 30 seconds, and a booking attempt also frees any expired hold on the seats it wants.
- **`SKIP LOCKED` in the expiry job,** so it never fights with a payment being processed on the same booking.
- **Idempotent webhooks.** Each event id is recorded in a unique column in the same transaction as the booking change. Duplicates are ignored, and a crash rolls back both together.
- **Late payment path.** If a payment succeeds after the hold ended, it becomes `REFUND_DUE` and the seats are not double-sold.
- **Money as integers (paise),** parsed from user input with `Decimal`, never floats.

## Concurrency results

The load test calls the booking service from 50 parallel workers (200 attempts) against a separate test database. Each mode removes a layer of protection. `--window 0.02` adds a 20 ms pause between the availability check and the write, so the race is reproducible instead of depending on luck.

| Date | Scenario | Mode | Race window (s) | Attempts | Successful | Rejected by checks | Rejected by DB constraint | Errors | Seats double-booked | Most holds on one seat | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-10 | hot | naive | 0.02 | 200 | 50 | 150 | 0 | 0 | 1 | 50 | 1.4 |
| 2026-12-10 | hot | constraint | 0.02 | 200 | 1 | 150 | 49 | 0 | 0 | 1 | 1.2 |
| 2026-12-10 | hot | safe | 0.02 | 200 | 1 | 199 | 0 | 0 | 0 | 1 | 1.2 |
| 2026-12-10 | hot | naive | 0.02 | 200 | 49 | 151 | 0 | 0 | 1 | 49 | 1.4 |
| 2026-12-10 | hot | constraint | 0.02 | 200 | 1 | 153 | 46 | 0 | 0 | 1 | 1.2 |
| 2026-12-10 | hot | safe | 0.02 | 200 | 1 | 199 | 0 | 0 | 0 | 1 | 1.3 |
| 2026-12-10 | hot | safe | 0.0 | 200 | 1 | 199 | 0 | 0 | 0 | 1 | 1.2 |
| 2026-12-10 | overlap | safe | 0.0 | 200 | 5 | 195 | 0 | 0 | 0 | 1 | 1.2 |

- **naive** (no locks, no unique constraint): about 50 buyers each got the same seat. This is the bug the project exists to prevent.
- **constraint** (no locks, unique constraint on): one buyer wins and the database rejects the rest, but 46-49 inserts fail inside the database.
- **safe** (the real code): one buyer wins and the other 199 are rejected by the application's checks. The database constraint is never triggered.
- **overlap** (200 buyers each wanting two of ten seats): 5 successful bookings, which is the maximum possible, with no errors or deadlocks.

The test calls the service layer directly rather than going through HTTP, and it runs against one MySQL server on one machine.

## Run it locally

Requirements: Python 3.10+, MySQL 8.

```bash
git clone https://github.com/AyushSingh2004-IND/seatlock.git
cd seatlock
python -m venv venv
venv\Scripts\activate          # Windows (use: source venv/bin/activate on Mac/Linux)
pip install -r requirements.txt
```

1. Create the database in MySQL: `CREATE DATABASE seatlock CHARACTER SET utf8mb4;`
2. Copy `.env.example` to `.env` and fill in your values. Generate secrets with `python -c "import secrets; print(secrets.token_hex(32))"`. URL-encode special characters in your database password (for example `@` becomes `%40`).
3. Create sample events and an admin account: `python seed.py` (it asks for an admin email and password).
4. Start the app: `python app.py`, then open http://127.0.0.1:5000.

### Trying the payment flow

Hold some seats, open the booking, and click **Pay now**. The test payment page lets you succeed, fail, or succeed with the webhook delivered twice. You can also send hand-made webhooks:

```bash
python tools/send_webhook.py PAYMENT_REF --amount 50000 --event-id evt_1
python tools/send_webhook.py PAYMENT_REF --amount 50000 --bad-signature
python tools/send_webhook.py PAYMENT_REF --amount 50000 --old
```

### Tests and load test

```bash
python -m pytest -q
```

The load test needs a second empty database named `seatlock_load` and `LOADTEST_DATABASE_URL` in `.env`:

```bash
python tools/load_test.py --mode naive --window 0.02
python tools/load_test.py --mode constraint --window 0.02
python tools/load_test.py --mode safe --window 0.02
python tools/load_test.py --mode safe --scenario overlap
```

Each run appends a row to `docs/load-test-results.md`.

## Project structure

```
seatlock/
├── app.py                  # app setup, error handlers, security headers
├── config.py               # settings from environment variables
├── models.py               # users, events, seats, bookings, payments, webhooks, audit log
├── scheduler.py            # background job that releases expired holds
├── seed.py                 # sample events and the first admin
├── webhook_security.py     # HMAC signing and verification
├── services/
│   ├── booking.py          # holds, cancellation, expiry, state machine
│   └── payments.py         # starting payments, idempotent webhook processing
├── routes/                 # auth, events, bookings, mockgateway, webhooks, admin
├── templates/              # Jinja templates (admin/ for the admin area)
├── static/style.css
├── tools/
│   ├── load_test.py        # concurrency load test
│   └── send_webhook.py     # send signed webhooks by hand
├── tests/                  # unit tests
└── docs/                   # load test results and screenshots
```

## Limitations and future work

- The payment gateway is a mock. A real provider (Razorpay or Stripe) would replace it, and refunds are only flagged here, not executed.
- The expiry job runs inside the app process. Running several app instances would run several jobs, which is safe because of `SKIP LOCKED`, but a dedicated worker would be cleaner.
- No rate limiting on login or booking endpoints yet.
- No email notifications for confirmed bookings.
- Database changes are applied through `db.create_all()`; a migration tool such as Flask-Migrate would be the next step.
- The load test exercises the service layer directly, not HTTP requests, and runs on a single machine.
- Times are stored and shown in UTC.