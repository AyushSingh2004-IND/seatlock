"""Concurrency load test for SeatLock seat holds.

Runs against a SEPARATE database (LOADTEST_DATABASE_URL), never your real one.

Examples:
  python tools/load_test.py --mode naive --window 0.02
  python tools/load_test.py --mode constraint --window 0.02
  python tools/load_test.py --mode safe --window 0.02
  python tools/load_test.py --mode safe --scenario overlap
"""
import argparse
import os
import random
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv()
test_url = os.getenv("LOADTEST_DATABASE_URL")
if not test_url or not test_url.rstrip("/").endswith("seatlock_load"):
    raise SystemExit("Set LOADTEST_DATABASE_URL in .env to a database named seatlock_load.")
os.environ["DATABASE_URL"] = test_url      # must happen before the app is imported

from sqlalchemy import text                                    # noqa: E402
from app import app                                            # noqa: E402
from models import db, User, Event, Seat, utcnow               # noqa: E402
from services.booking import hold_seats, BookingError          # noqa: E402

ATTEMPTS = 200
WORKERS = 50
SEAT_COUNT = 10


def unique_index_name():
    row = db.session.execute(text(
        "SELECT INDEX_NAME FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND table_name = 'booking_seat' "
        "AND column_name = 'active_seat_id' AND non_unique = 0")).first()
    return row[0] if row else None


def prepare(mode):
    """Wipe old bookings, set the index state for this mode, create test data."""
    with app.app_context():
        db.session.execute(text("DELETE FROM payment"))
        db.session.execute(text("DELETE FROM booking_seat"))
        db.session.execute(text("DELETE FROM booking"))
        db.session.commit()

        name = unique_index_name()
        if mode == "naive" and name is not None:
            db.session.execute(text(f"ALTER TABLE booking_seat DROP INDEX `{name}`"))
        elif mode != "naive" and name is None:
            db.session.execute(text(
                "ALTER TABLE booking_seat ADD UNIQUE INDEX active_seat_id (active_seat_id)"))
        db.session.commit()

        event = Event.query.filter_by(name="Load Test Event").first()
        if event is None:
            event = Event(name="Load Test Event", venue="Test Hall",
                          starts_at=utcnow() + timedelta(days=30))
            db.session.add(event)
            db.session.flush()
            for number in range(1, SEAT_COUNT + 1):
                db.session.add(Seat(event_id=event.id, label=f"A{number}",
                                    price_paise=10000))

        existing = {u.email for u in
                    User.query.filter(User.email.like("%@loadtest.local")).all()}
        for i in range(1, ATTEMPTS + 1):
            email = f"user{i}@loadtest.local"
            if email not in existing:
                db.session.add(User(email=email, password_hash="not-a-real-hash"))
        db.session.commit()

        seat_ids = [s.id for s in
                    Seat.query.filter_by(event_id=event.id).order_by(Seat.id)]
        user_ids = [u.id for u in
                    User.query.filter(User.email.like("%@loadtest.local"))
                    .order_by(User.id)][:ATTEMPTS]
        return event.id, seat_ids, user_ids


def build_jobs(scenario, seat_ids, user_ids):
    rng = random.Random(42)
    if scenario == "hot":                       # everyone wants the same seat
        return [(uid, [seat_ids[0]]) for uid in user_ids]
    return [(uid, rng.sample(seat_ids, 2)) for uid in user_ids]   # overlapping pairs


def run(mode, scenario, window):
    event_id, seat_ids, user_ids = prepare(mode)
    jobs = build_jobs(scenario, seat_ids, user_ids)
    locking = mode == "safe"
    barrier = threading.Barrier(WORKERS)

    def attempt(indexed_job):
        index, (user_id, seats) = indexed_job
        with app.app_context():
            try:
                db.session.execute(text("SELECT 1"))     # check out a connection first
                if index < WORKERS:
                    barrier.wait(timeout=30)             # the first wave starts together
                hold_seats(user_id, event_id, seats, locking=locking,
                           _race_window=window)
                return "success"
            except BookingError as error:
                if "just taken" in str(error):
                    return "constraint"          # caught by the database UNIQUE guard
                return "checked"                 # caught by the application's checks
            except Exception as error:           # anything unexpected
                return f"error:{type(error).__name__}"

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(attempt, enumerate(jobs)))
    elapsed = time.perf_counter() - started

    counts = Counter(results)
    errors = sum(n for key, n in counts.items() if key.startswith("error:"))

    with app.app_context():
        doubled = db.session.execute(text(
            "SELECT COUNT(*) FROM (SELECT active_seat_id FROM booking_seat "
            "WHERE active_seat_id IS NOT NULL GROUP BY active_seat_id "
            "HAVING COUNT(*) > 1) d")).scalar()
        most_holds = db.session.execute(text(
            "SELECT COALESCE(MAX(c), 0) FROM (SELECT COUNT(*) c FROM booking_seat "
            "WHERE active_seat_id IS NOT NULL GROUP BY active_seat_id) t")).scalar()

    success = counts["success"]
    passed = doubled == 0 and errors == 0 and (scenario != "hot" or success == 1)

    print(f"\nScenario: {scenario} | mode: {mode} | race window: {window}s | "
          f"attempts: {ATTEMPTS} | workers: {WORKERS}")
    print(f"  successful holds:               {success}")
    print(f"  rejected by application checks: {counts['checked']}")
    print(f"  rejected by database constraint:{counts['constraint']:>4}")
    print(f"  unexpected errors:              {errors}")
    for key, n in counts.items():
        if key.startswith("error:"):
            print(f"      {key}: {n}")
    print(f"  seats double-booked:            {doubled}")
    print(f"  most holds on a single seat:    {most_holds}")
    print(f"  time: {elapsed:.1f}s ({ATTEMPTS / elapsed:.0f} requests/s)")
    print("RESULT:", "PASS" if passed else "FAIL (double booking or errors)")

    results_file = ROOT / "docs" / "load-test-results.md"
    if not results_file.exists():
        results_file.write_text(
            "| Date | Scenario | Mode | Race window (s) | Attempts | Successful | "
            "Rejected by checks | Rejected by DB constraint | Errors | "
            "Seats double-booked | Most holds on one seat | Seconds |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    with results_file.open("a") as f:
        f.write(f"| {time.strftime('%Y-%m-%d')} | {scenario} | {mode} | {window} | "
                f"{ATTEMPTS} | {success} | {counts['checked']} | {counts['constraint']} | "
                f"{errors} | {doubled} | {most_holds} | {elapsed:.1f} |\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["naive", "constraint", "safe"], required=True)
    parser.add_argument("--scenario", choices=["hot", "overlap"], default="hot")
    parser.add_argument("--window", type=float, default=0.0,
                        help="seconds of delay between check and write (widens the race)")
    args = parser.parse_args()
    run(args.mode, args.scenario, args.window)