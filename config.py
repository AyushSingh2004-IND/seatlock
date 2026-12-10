import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = False   # set to True when served over HTTPS

    HOLD_MINUTES = int(os.getenv("HOLD_MINUTES", "10"))              # how long selected seats are held
    WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")
    WEBHOOK_URL = os.getenv("WEBHOOK_URL", "http://127.0.0.1:5000/webhooks/payments")
    PAYMENT_GRACE_MINUTES = int(os.getenv("PAYMENT_GRACE_MINUTES", "5"))
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_size": 30,
        "max_overflow": 30,
        "isolation_level": "READ COMMITTED",
    }