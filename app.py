import os
from flask import Flask
from config import Config
from models import db

app = Flask(__name__)
app.config.from_object(Config)

if not app.config["SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY is not set. Check your .env file.")

db.init_app(app)

with app.app_context():
    db.create_all()


@app.route("/")
def home():
    return "SeatLock is running"


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1")