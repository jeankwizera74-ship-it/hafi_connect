"""Settings. Real values come from environment variables, never from the code."""
import os
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    PRODUCTION = os.environ.get("HAFI_ENV") == "production"
    SECRET_KEY = os.environ.get("HAFI_SECRET_KEY")
    DATABASE = os.environ.get("HAFI_DATABASE", os.path.join(BASE_DIR, "instance", "hafi.db"))
    # Share of a completed booking owed to the platform. 0 during the free launch.
    COMMISSION_RATE = float(os.environ.get("HAFI_COMMISSION_RATE", "0"))
    SUPPORT_PHONE = os.environ.get("HAFI_SUPPORT_PHONE", "")
    SUPPORT_EMAIL = os.environ.get("HAFI_SUPPORT_EMAIL", "")
    # Encrypts photos, IDs and CVs. Losing this key makes the stored files unreadable.
    FILE_KEY = os.environ.get("HAFI_FILE_KEY")
    SIGHTENGINE_USER = os.environ.get("HAFI_SIGHTENGINE_USER", "")
    SIGHTENGINE_SECRET = os.environ.get("HAFI_SIGHTENGINE_SECRET", "")
    AI_LIMIT = float(os.environ.get("HAFI_AI_LIMIT", "0.5"))
    # SMS: africastalking, console or off. Empty = chosen automatically.
    SMS_PROVIDER = os.environ.get("HAFI_SMS_PROVIDER", "")
    AT_USERNAME = os.environ.get("HAFI_AT_USERNAME", "")
    AT_API_KEY = os.environ.get("HAFI_AT_API_KEY", "")
    AT_SENDER = os.environ.get("HAFI_AT_SENDER", "")
    # Payments: momo, test or off. Empty = chosen automatically.
    PAYMENTS = os.environ.get("HAFI_PAYMENTS", "")
    MOMO_BASE_URL = os.environ.get("HAFI_MOMO_BASE_URL", "https://sandbox.momodeveloper.mtn.com")
    MOMO_ENVIRONMENT = os.environ.get("HAFI_MOMO_ENVIRONMENT", "sandbox")
    MOMO_CURRENCY = os.environ.get("HAFI_MOMO_CURRENCY", "")
    MOMO_SUBSCRIPTION_KEY = os.environ.get("HAFI_MOMO_SUBSCRIPTION_KEY", "")
    MOMO_API_USER = os.environ.get("HAFI_MOMO_API_USER", "")
    MOMO_API_KEY = os.environ.get("HAFI_MOMO_API_KEY", "")
    # RWF price per number of days featured
    PRICES = {7: int(os.environ.get("HAFI_PRICE_7", "2000")), 30: int(os.environ.get("HAFI_PRICE_30", "6000"))}
    PRICE_PREMIUM = int(os.environ.get("HAFI_PRICE_PREMIUM", "10000"))  # 30 days
    # Active marketplace listings allowed at once
    FREE_LISTINGS = int(os.environ.get("HAFI_FREE_LISTINGS", "5"))
    PREMIUM_LISTINGS = int(os.environ.get("HAFI_PREMIUM_LISTINGS", "20"))
    SEND_FILE_MAX_AGE_DEFAULT = 7 * 86400  # static files; their links change when they do
    TRUST_PROXY = os.environ.get("HAFI_TRUST_PROXY") == "1"

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = PRODUCTION
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    MAX_CONTENT_LENGTH = 64 * 1024  # upload pages get a larger limit (security.py)
