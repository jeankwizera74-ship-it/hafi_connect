"""Application factory."""
import os
import secrets
from datetime import date

from cryptography.fernet import Fernet
from flask import Flask, g, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from . import constants, db, i18n, locations, notify, security


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    app.config.update(overrides or {})

    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    if not app.config["SECRET_KEY"]:
        if app.config["PRODUCTION"]:
            raise RuntimeError("Set HAFI_SECRET_KEY before running in production.")
        app.config["SECRET_KEY"] = _dev_secret(os.path.dirname(app.config["DATABASE"]))
    if not app.config["FILE_KEY"]:
        if app.config["PRODUCTION"]:
            raise RuntimeError("Set HAFI_FILE_KEY before running in production.")
        app.config["FILE_KEY"] = _dev_file_key(os.path.dirname(app.config["DATABASE"]))
    live = app.config["PRODUCTION"]
    if not app.config["SMS_PROVIDER"]:
        app.config["SMS_PROVIDER"] = ("africastalking" if app.config["AT_API_KEY"] else "off") if live else "console"
    if not app.config["PAYMENTS"]:
        app.config["PAYMENTS"] = "momo" if app.config["MOMO_API_KEY"] else ("off" if live else "test")
    if live and (app.config["PAYMENTS"] == "test" or app.config["SMS_PROVIDER"] == "console"):
        raise RuntimeError("Test payments and console SMS are not allowed in production.")
    if not app.config["MOMO_CURRENCY"]:  # MTN's sandbox only accepts EUR
        app.config["MOMO_CURRENCY"] = "EUR" if (app.config["PAYMENTS"] == "momo"
                                                and app.config["MOMO_ENVIRONMENT"] == "sandbox") else "RWF"
    if app.config["TRUST_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    security.init_app(app)
    i18n.init_app(app)

    from .routes import (account, admin, auth, businesses, community, extras, jobs, main, market,
                         services)
    for module in (main, auth, services, jobs, businesses, account, admin, extras, market, community):
        app.register_blueprint(module.bp)

    from . import commands
    commands.init_app(app)

    version = int(max(os.path.getmtime(os.path.join(app.static_folder, name))
                      for name in ("css/style.css", "js/main.js")))

    @app.context_processor
    def extras_context():
        def listing_photos(kind, target_id):
            return db.query("SELECT id FROM photos WHERE kind=? AND target_id=? AND status='approved'",
                            (kind, target_id))
        def is_saved(kind, target_id):
            return db.one("SELECT 1 FROM saved WHERE user_id=? AND kind=? AND target_id=?",
                          (g.user["id"], kind, target_id)) is not None
        user = g.get("user")
        messages = user and db.one("SELECT COUNT(*) n FROM messages WHERE recipient_id=? AND seen=0",
                                   (user["id"],))["n"]
        return {"unread": notify.unread(user["id"]) if user else 0, "unread_messages": messages or 0,
                "listing_photos": listing_photos, "is_saved": is_saved}

    @app.context_processor
    def shared():
        return {
            "CATEGORIES": constants.CATEGORIES,
            "DISTRICTS": constants.DISTRICTS,
            "MARKET_KINDS": constants.MARKET_KINDS,
            "PROVINCES": locations.PROVINCES,
            "PLACES": locations.TREE,
            "ASSET_VERSION": version,
            "JOB_TYPES": constants.JOB_TYPES,
            "today": date.today().isoformat(),
        }

    for code in (400, 403, 404, 413, 429, 500):
        app.register_error_handler(code, _error_page)

    with app.app_context():
        db.init_db()
    return app


def _dev_secret(folder):
    """Stable random key for local testing, so restarts keep you logged in."""
    path = os.path.join(folder, "dev_secret")
    if not os.path.exists(path):
        with open(path, "w") as handle:
            handle.write(secrets.token_hex(32))
    with open(path) as handle:
        return handle.read().strip()


def _dev_file_key(folder):
    path = os.path.join(folder, "dev_file_key")
    if not os.path.exists(path):
        with open(path, "wb") as handle:
            handle.write(Fernet.generate_key())
    with open(path, "rb") as handle:
        return handle.read().strip()


def _error_page(error):
    code = getattr(error, "code", 500)
    return render_template("error.html", code=code), code
