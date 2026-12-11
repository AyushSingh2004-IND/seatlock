import os
from flask import Flask, redirect, url_for, flash, render_template, request
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect, CSRFError
from config import Config
from models import db, User
from routes.auth import auth
from routes.events import events
from routes.bookings import bookings
from routes.mockgateway import mockgateway
from routes.webhooks import webhooks, receive_payment_webhook
from routes.admin import admin
from scheduler import start_scheduler

app = Flask(__name__)
app.config.from_object(Config)

if not app.config["SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY is not set. Check your .env file.")
if not app.config["WEBHOOK_SECRET"]:
    raise RuntimeError("WEBHOOK_SECRET is not set. Check your .env file.")

db.init_app(app)
csrf = CSRFProtect(app)
csrf.exempt(receive_payment_webhook)   # called by the gateway, not a browser form;
                                       # it is protected by its signature instead

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.init_app(app)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


@app.after_request
def set_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.template_filter("money")
def money(paise):
    return f"\u20b9{paise / 100:,.2f}"


@app.errorhandler(CSRFError)
def csrf_error(e):
    flash("Your session expired or the form was invalid. Please try again.", "error")
    return redirect(url_for("auth.login"))


@app.errorhandler(400)
def bad_request(e):
    return render_template("error.html", code=400,
                           message="That request was not valid."), 400


@app.errorhandler(403)
def forbidden(e):
    return render_template("error.html", code=403,
                           message="You do not have permission to view this page."), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404,
                           message="That page could not be found."), 404


@app.errorhandler(500)
def server_error(e):
    db.session.rollback()
    return render_template("error.html", code=500,
                           message="Something went wrong on our side. Please try again."), 500


app.register_blueprint(auth)
app.register_blueprint(events)
app.register_blueprint(bookings)
app.register_blueprint(mockgateway)
app.register_blueprint(webhooks)
app.register_blueprint(admin)

with app.app_context():
    db.create_all()


@app.route("/")
def home():
    return redirect(url_for("events.list_events"))


if __name__ == "__main__":
    debug = os.getenv("FLASK_DEBUG") == "1"
    scheduler_enabled = os.getenv("DISABLE_SCHEDULER") != "1"
    # In debug mode Flask runs two processes; start the job only in the one
    # that serves requests, so it does not run twice.
    if scheduler_enabled and (not debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true"):
        start_scheduler(app)
    app.run(debug=debug)