import getpass
from datetime import timedelta

import bcrypt

from app import app
from models import db, User, Event, Seat, utcnow

ROWS = "ABCDE"
SEATS_PER_ROW = 8


def create_event(name, venue, days_ahead, description):
    event = Event(name=name, venue=venue, description=description,
                  starts_at=utcnow() + timedelta(days=days_ahead))
    db.session.add(event)
    db.session.flush()                      # assigns event.id
    for row in ROWS:
        price = 50000 if row in "AB" else 30000       # paise
        for number in range(1, SEATS_PER_ROW + 1):
            db.session.add(Seat(event_id=event.id, label=f"{row}{number}",
                                price_paise=price))


with app.app_context():
    if Event.query.count() == 0:
        create_event("Rock Night Live", "City Arena", 14, "An evening of live rock.")
        create_event("Stand-up Special", "Town Hall", 21, "A night of stand-up comedy.")
        db.session.commit()
        print("Created 2 events with 40 seats each.")
    else:
        print("Events already exist; skipping.")

    email = input("Admin email: ").strip().lower()
    password = getpass.getpass("Admin password (min 8 characters): ")
    if len(password) < 8:
        raise SystemExit("Password too short.")

    user = User.query.filter_by(email=email).first()
    if user is None:
        hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
        user = User(email=email, password_hash=hashed.decode("utf-8"))
        db.session.add(user)
    user.role = "admin"
    db.session.commit()
    print(f"{email} is now an admin.")