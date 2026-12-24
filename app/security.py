"""Sessions, CSRF protection, access control, rate limiting and security headers."""
import hmac
import secrets
import time
from functools import wraps
from urllib.parse import urlsplit

from flask import current_app, abort, flash, g, redirect, request, session, url_for

from . import db
from .i18n import t


ADMIN_SESSION = 8 * 3600  # admins sign in again after this many seconds


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def login_user(user):
    lang = session.get("lang")
    session.clear()  # prevents session fixation
    session["uid"] = user["id"]
    session["ver"] = user["session_version"]
    session.permanent = True
    session["at"] = int(time.time())
    if lang:
        session["lang"] = lang


def login_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash(t("Please log in first."), "info")
                return redirect(url_for("auth.login", next=request.path))
            if roles and g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def verified_required(view):
    """Only people whose identity a moderator approved may publish or contact others."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin" and not db.one(
                "SELECT 1 FROM verifications WHERE user_id=? AND status='approved'", (g.user["id"],)):
            flash(t("Your identity must be verified before you can do this."), "info")
            return redirect(url_for("account.verify"))
        if g.user["role"] != "admin" and current_app.config["SMS_PROVIDER"] != "off" and not db.one(
                "SELECT 1 FROM phone_checks WHERE user_id=? AND verified=1", (g.user["id"],)):
            flash(t("Verify your phone number first."), "info")
            return redirect(url_for("extras.phone"))
        return view(*args, **kwargs)
    return wrapped


def safe_next(target):
    """Only allow redirects back to our own pages."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        parts = urlsplit(target)
        if not parts.scheme and not parts.netloc:
            return target
    return url_for("account.dashboard")


def too_many(action, limit, seconds, who=None):
    """Record an attempt and say whether this caller has passed the limit."""
    key = f"{action}:{who or request.remote_addr}"
    now = time.time()
    db.execute("DELETE FROM attempts WHERE ts < ?", (now - 86400,))
    count = db.one("SELECT COUNT(*) n FROM attempts WHERE key=? AND ts>?", (key, now - seconds))["n"]
    if count >= limit:
        return True
    db.execute("INSERT INTO attempts (key, ts) VALUES (?, ?)", (key, now))
    return False


def init_app(app):
    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        uid = session.get("uid")
        if uid:
            user = db.one("SELECT * FROM users WHERE id=?", (uid,))
            expired = user and user["role"] == "admin" and time.time() - session.get("at", 0) > ADMIN_SESSION
            if user and user["is_active"] and user["session_version"] == session.get("ver") and not expired:
                g.user = user
            else:
                session.clear()
        if request.path in ("/register", "/account/verify") or request.path.startswith("/account/photos/") or (
                request.path.startswith("/market/") and request.path.endswith(("/new", "/edit"))):
            request.max_content_length = 20 * 1024 * 1024
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            if not sent or not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()):
                abort(400)

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        if app.config["PRODUCTION"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if g.get("user") is not None:
            response.headers["Cache-Control"] = "no-store"
        return response

    app.jinja_env.globals["csrf_token"] = csrf_token
