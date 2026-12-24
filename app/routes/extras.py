"""Phone verification, notifications, listing photos and paying to be featured."""
import hmac
import secrets
import time
from hashlib import sha256

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template,
                   request, url_for)

from .. import db, identity, payments, sms
from ..i18n import t
from ..listing import TABLES
from ..security import login_required, too_many, verified_required
from ..validators import ANY_PHONE_RE, Form, clean_phone

bp = Blueprint("extras", __name__)
MAX_PHOTOS = 3


# ---- phone verification -------------------------------------------------
def _hash(code):
    return hmac.new(current_app.config["SECRET_KEY"].encode(), f"{g.user['id']}:{code}".encode(),
                    sha256).hexdigest()


def send_code():
    if too_many("sms", 3, 3600, g.user["id"]) or too_many("sms-ip", 20, 3600):
        return False
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.execute("INSERT OR REPLACE INTO phone_checks (user_id,code_hash,expires,tries,verified) "
               "VALUES (?,?,?,0,0)", (g.user["id"], _hash(code), time.time() + 600))
    return sms.send(g.user["phone"], f"Hafi Connect code: {code}. It expires in 10 minutes.")


@bp.route("/account/phone", methods=["GET", "POST"])
@login_required()
def phone():
    row = db.one("SELECT * FROM phone_checks WHERE user_id=?", (g.user["id"],))
    if not sms.enabled() or (row and row["verified"]):
        return redirect(url_for("account.dashboard"))
    if request.method == "POST":
        if request.form.get("action") == "send":
            flash(t("Code sent by SMS.") if send_code() else t("We could not send a code. Try again later."),
                  "info")
            return redirect(url_for(".phone"))
        code = request.form.get("code", "").strip()
        if row and row["expires"] > time.time() and row["tries"] < 5:
            db.execute("UPDATE phone_checks SET tries=tries+1 WHERE user_id=?", (g.user["id"],))
            if hmac.compare_digest(row["code_hash"], _hash(code)):
                db.execute("UPDATE phone_checks SET verified=1 WHERE user_id=?", (g.user["id"],))
                flash(t("Your phone number is verified."), "success")
                return redirect(url_for("account.dashboard"))
        flash(t("Wrong or expired code."), "error")
    return render_template("account/phone.html")


# ---- notifications ------------------------------------------------------
@bp.get("/account/notifications")
@login_required()
def notifications():
    rows = db.query("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50", (g.user["id"],))
    db.execute("UPDATE notifications SET seen=1 WHERE user_id=?", (g.user["id"],))
    return render_template("account/notifications.html", rows=rows)


# ---- listing photos ------------------------------------------------------
def _own_listing(kind, target_id):
    sql = {"provider": "SELECT * FROM providers WHERE id=? AND user_id=?",
           "business": "SELECT * FROM businesses WHERE id=? AND user_id=?",
           "job": "SELECT j.* FROM jobs j JOIN businesses b ON b.id=j.business_id "
                  "WHERE j.id=? AND b.user_id=?",
           "product": "SELECT * FROM products WHERE id=? AND user_id=?"}.get(kind)
    row = sql and db.one(sql, (target_id, g.user["id"]))
    if not row:
        abort(404)
    return row


@bp.route("/account/photos/<any(provider, business):kind>/<int:target_id>", methods=["GET", "POST"])
@login_required("worker", "business")
@verified_required
def photos(kind, target_id):
    _own_listing(kind, target_id)
    rows = db.query("SELECT id, status FROM photos WHERE kind=? AND target_id=?", (kind, target_id))
    if request.method == "POST":
        form = Form(request.form)
        cleaned = identity.read_photo(request.files.get("photo"))
        if len(rows) >= MAX_PHOTOS:
            form.errors.append(t("You can add up to 3 photos."))
        elif not cleaned:
            form.errors.append(t("Choose a JPG or PNG photo up to 5 MB."))
        elif too_many("photo", 10, 86400, g.user["id"]):
            form.errors.append(t("Too many attempts. Please try again later."))
        else:
            jpeg, flagged = cleaned
            score = None if flagged else identity.ai_score(jpeg)
            if flagged or (score is not None and score >= current_app.config["AI_LIMIT"]):
                form.errors.append(t(identity.AI_MESSAGE))
        if form.errors:
            flash(form.errors[0], "error")
        else:
            db.save("photos", {"kind": kind, "target_id": target_id, "data": cleaned[0]})
            flash(t("Photo saved. It will appear after our team approves it."), "success")
        return redirect(url_for(".photos", kind=kind, target_id=target_id))
    return render_template("account/photos.html", rows=rows, kind=kind, target_id=target_id)


@bp.post("/account/photos/<int:photo_id>/delete")
@login_required("worker", "business")
def delete_photo(photo_id):
    row = db.one("SELECT kind, target_id FROM photos WHERE id=?", (photo_id,))
    if not row:
        abort(404)
    _own_listing(row["kind"], row["target_id"])
    db.execute("DELETE FROM photos WHERE id=?", (photo_id,))
    return redirect(url_for(".photos", kind=row["kind"], target_id=row["target_id"]))


@bp.get("/photo/<int:photo_id>")
def photo(photo_id):
    row = db.one("SELECT * FROM photos WHERE id=?", (photo_id,))
    if not row or row["kind"] not in ("provider", "business"):
        abort(404)
    listing = db.one(f"SELECT l.status, l.user_id, u.is_active FROM {TABLES[row['kind']]} l "
                     "JOIN users u ON u.id=l.user_id WHERE l.id=?", (row["target_id"],))
    public = listing and listing["status"] == "approved" and listing["is_active"] and row["status"] == "approved"
    private = g.user and listing and (g.user["role"] == "admin" or g.user["id"] == listing["user_id"])
    if not (public or private):
        abort(404)
    return Response(row["data"], mimetype="image/jpeg")


# ---- featured listings ----------------------------------------------------
@bp.route("/account/promote/<any(provider, business, job, product):kind>/<int:target_id>",
          methods=["GET", "POST"])
@login_required("customer", "worker", "business")
@verified_required
def promote(kind, target_id):
    listing = _own_listing(kind, target_id)
    mode = current_app.config["PAYMENTS"]
    if request.method == "POST":
        if mode == "off" or listing["status"] != "approved":
            abort(403)
        form = Form(request.form)
        days = form.choice("days", "How long", [str(d) for d in current_app.config["PRICES"]])
        number = _payer(form)
        if not form.errors:
            payment_id = payments.start(g.user["id"], kind, target_id, int(days), number)
            return redirect(url_for(".payment", payment_id=payment_id))
        flash(form.errors[0], "error")
    return render_template("account/promote.html", listing=listing, mode=mode,
                           prices=current_app.config["PRICES"])


def _payer(form):
    """The Mobile Money number that will pay. Adds any problem to form.errors."""
    number = form.phone("phone", "Mobile Money number")
    if current_app.config["PAYMENTS"] == "test" and not number:  # lets the 070 demo accounts try
        number = clean_phone(request.form.get("phone"), ANY_PHONE_RE)
        if number:
            form.errors.pop()
    if not form.errors and too_many("pay", 5, 3600, g.user["id"]):
        form.errors.append(t("Too many attempts. Please try again later."))
    return number


@bp.route("/account/premium", methods=["GET", "POST"])
@login_required("business")
@verified_required
def premium():
    mode = current_app.config["PAYMENTS"]
    if request.method == "POST":
        if mode == "off":
            abort(403)
        form = Form(request.form)
        number = _payer(form)
        if not form.errors:
            payment_id = payments.start(g.user["id"], "premium", g.user["id"], 30, number,
                                        current_app.config["PRICE_PREMIUM"])
            return redirect(url_for(".payment", payment_id=payment_id))
        flash(form.errors[0], "error")
    return render_template("account/premium.html", mode=mode)


@bp.route("/account/payment/<int:payment_id>", methods=["GET", "POST"])
@login_required()
def payment(payment_id):
    row = db.one("SELECT * FROM payments WHERE id=? AND user_id=?", (payment_id, g.user["id"]))
    if not row:
        abort(404)
    if request.method == "POST":
        payments.refresh(row)
        return redirect(url_for(".payment", payment_id=payment_id))
    return render_template("account/payment.html", p=row, mode=current_app.config["PAYMENTS"])
