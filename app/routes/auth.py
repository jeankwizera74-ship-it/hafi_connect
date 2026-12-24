import hmac
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from hashlib import sha256

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db, sms, totp
from .extras import send_code
from ..identity import check_photos, read_uploads, save_documents
from ..constants import DISTRICTS
from ..i18n import t
from ..notify import notify
from ..security import login_user, safe_next, too_many
from ..validators import ANY_PHONE_RE, Form, clean_phone, strong_password

bp = Blueprint("auth", __name__)
ROLES = ("customer", "worker", "business")
# Checked when no account matches, so response time does not reveal who is registered.
DUMMY_HASH = generate_password_hash("not-a-real-password")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("account.dashboard"))
    errors = []
    if request.method == "POST":
        form = Form(request.form)
        data = {
            "role": form.choice("role", "Account type", ROLES),
            "full_name": form.text("full_name", "Full name", min_len=3, max_len=80),
            "phone": form.phone("phone", "Phone number"),
            "email": form.email("email", "Email (optional)"),
            "district": form.choice("district", "District", DISTRICTS),
        }
        password = request.form.get("password", "")
        if not strong_password(password):
            form.error("Password", "Use 8 characters or more, with both letters and numbers.")
        if password != request.form.get("confirm", ""):
            form.error("Password", "The two passwords are not the same.")
        form.must_accept("consent", "You must accept the Terms and Privacy Notice.")
        form.must_accept("adult", "You must be 18 or older to register.")
        form.must_accept("id_consent", "Agree to the identity check to continue.")
        found = read_uploads(request.files, form, data["role"] == "worker")
        if not form.errors and db.one("SELECT 1 FROM users WHERE phone=? OR email=?",
                                      (data["phone"], data["email"])):
            form.errors.append(t("This phone number or email already has an account."))
        if not form.errors and too_many("register", 40, 3600):
            form.errors.append(t("Too many attempts. Please try again later."))
        notes = "" if form.errors else check_photos(found, form)
        if not form.errors:
            data["password_hash"] = generate_password_hash(password)
            data["consent_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            try:
                user_id = db.save("users", data)
            except sqlite3.IntegrityError:
                form.errors.append(t("This phone number or email already has an account."))
            else:
                save_documents(user_id, found, notes)
                login_user(db.one("SELECT * FROM users WHERE id=?", (user_id,)))
                flash(t("Account created. Our team will check your documents."), "success")
                if sms.enabled():
                    g.user = db.one("SELECT * FROM users WHERE id=?", (user_id,))
                    send_code()
                    return redirect(url_for("extras.phone"))
                return redirect(url_for("account.dashboard"))
        errors = form.errors
    return render_template("auth/register.html", errors=errors,
                           role=request.values.get("role", "customer"))


def authenticate(form, admin_only=False):
    """Log the person in and return None, or return the error to show."""
    identifier = form.get("identifier", "").strip().lower()[:120]
    password = form.get("password", "")[:128]
    key = clean_phone(identifier, ANY_PHONE_RE) or identifier
    if too_many("login-ip", 100, 900) or too_many("login-user", 6, 900, key):
        return t("Too many attempts. Please try again later.")
    user = db.one("SELECT * FROM users WHERE phone=? OR email=?", (key, identifier))
    good = check_password_hash(user["password_hash"] if user else DUMMY_HASH, password)
    if not (user and good and user["is_active"]) or (admin_only and user["role"] != "admin"):
        return t("Wrong phone/email or password.")
    second = db.one("SELECT * FROM admin_2fa WHERE user_id=?", (user["id"],))
    if second:
        if not admin_only:
            return t("Use the Admin login link at the bottom of the page.")
        step = totp.matching_step(second["secret"], form.get("code", "").strip(), second["last_step"])
        if not step:
            return t("Wrong or expired code.")
        db.execute("UPDATE admin_2fa SET last_step=? WHERE user_id=?", (step, user["id"]))
    db.execute("DELETE FROM attempts WHERE key=?", (f"login-user:{key}",))
    login_user(user)
    return None


@bp.route("/login", methods=["GET", "POST"])
def login():
    errors = []
    if request.method == "POST":
        error = authenticate(request.form)
        if not error:
            return redirect(safe_next(request.args.get("next")))
        errors = [error]
    return render_template("auth/login.html", errors=errors)


@bp.post("/logout")
def logout():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    flash(t("You are logged out."), "info")
    return redirect(url_for("main.home"))


# ---- forgotten password -------------------------------------------------
def _reset_hash(user_id, code):
    return hmac.new(current_app.config["SECRET_KEY"].encode(), f"reset:{user_id}:{code}".encode(),
                    sha256).hexdigest()


def _resettable(number):
    """Admins are excluded: a stolen SIM card must not open an admin account."""
    return number and db.one("SELECT * FROM users WHERE phone=? AND is_active=1 AND role!='admin'", (number,))


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "POST" and sms.enabled():
        number = clean_phone(request.form.get("phone", "")[:30], ANY_PHONE_RE)
        if too_many("forgot-ip", 10, 3600) or (number and too_many("forgot", 3, 3600, number)):
            flash(t("Too many attempts. Please try again later."), "error")
            return redirect(url_for(".forgot"))
        user = _resettable(number)
        if user:
            code = f"{secrets.randbelow(1_000_000):06d}"
            db.execute("INSERT OR REPLACE INTO reset_codes (user_id,code_hash,expires,tries) VALUES (?,?,?,0)",
                       (user["id"], _reset_hash(user["id"], code), time.time() + 600))
            sms.send(user["phone"], f"Hafi Connect password code: {code}. It expires in 10 minutes. "
                                    "Do not share it with anyone.")
        # The same answer either way, so nobody can find out who is registered.
        flash(t("If that number has an account, we sent it a code."), "info")
        return redirect(url_for(".reset"))
    return render_template("auth/forgot.html", enabled=sms.enabled())


@bp.route("/reset", methods=["GET", "POST"])
def reset():
    if not sms.enabled():
        return redirect(url_for(".forgot"))
    errors = []
    if request.method == "POST":
        password = request.form.get("password", "")
        number = clean_phone(request.form.get("phone", "")[:30], ANY_PHONE_RE)
        code = request.form.get("code", "").strip()
        if not strong_password(password):
            errors.append(t("Use 8 characters or more, with both letters and numbers."))
        elif too_many("reset-ip", 20, 3600):
            errors.append(t("Too many attempts. Please try again later."))
        else:
            user = _resettable(number)
            row = user and db.one("SELECT * FROM reset_codes WHERE user_id=?", (user["id"],))
            good = False
            if row and row["expires"] > time.time() and row["tries"] < 5:
                db.execute("UPDATE reset_codes SET tries=tries+1 WHERE user_id=?", (user["id"],))
                good = hmac.compare_digest(row["code_hash"], _reset_hash(user["id"], code))
            if not good:
                errors.append(t("Wrong or expired code."))
            else:
                db.execute("UPDATE users SET password_hash=?, session_version=session_version+1 WHERE id=?",
                           (generate_password_hash(password), user["id"]))
                db.execute("DELETE FROM reset_codes WHERE user_id=?", (user["id"],))
                db.execute("DELETE FROM attempts WHERE key=?", (f"login-user:{number}",))
                # Receiving the code also proves the phone number.
                db.execute("INSERT INTO phone_checks (user_id,verified) VALUES (?,1) "
                           "ON CONFLICT(user_id) DO UPDATE SET verified=1", (user["id"],))
                notify(user["id"], "Your password was changed.", "/account/profile")
                session.pop("uid", None)
                flash(t("Password changed. You can now log in."), "success")
                return redirect(url_for(".login"))
    return render_template("auth/reset.html", errors=errors)
