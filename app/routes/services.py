from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from .. import db
from ..i18n import t
from ..notify import notify
from ..listing import featured_first, reviews_for, save_review, search
from ..security import verified_required, login_required, too_many
from ..validators import Form

bp = Blueprint("services", __name__, url_prefix="/services")

SELECT = ("SELECT p.*, u.full_name, (SELECT ROUND(AVG(rating),1) FROM reviews WHERE "
          "target_type='provider' AND target_id=p.id AND hidden=0) rating "
          "FROM providers p JOIN users u ON u.id=p.user_id")


@bp.get("/")
def index():
    result = search(SELECT, "p.status='approved' AND u.is_active=1",
                    ["u.full_name", "p.skills", "p.description", "p.sector"],
                    featured_first("p"), "p")
    return render_template("services/index.html", **result)


def get_visible(provider_id):
    provider = db.one(f"{SELECT} WHERE p.id=? AND u.is_active=1", (provider_id,))
    if not provider:
        abort(404)
    owner = g.user and g.user["id"] == provider["user_id"]
    if provider["status"] != "approved" and not owner and not (g.user and g.user["role"] == "admin"):
        abort(404)
    return provider


@bp.get("/<int:provider_id>")
def detail(provider_id):
    provider = get_visible(provider_id)
    reviews, average = reviews_for("provider", provider_id)
    can_review = bool(g.user and db.one(
        "SELECT 1 FROM bookings WHERE provider_id=? AND customer_id=? AND status='completed'",
        (provider_id, g.user["id"])))
    return render_template("services/detail.html", p=provider, reviews=reviews,
                           average=average, can_review=can_review)


@bp.post("/<int:provider_id>/book")
@login_required()
@verified_required
def book(provider_id):
    provider = get_visible(provider_id)
    if provider["status"] != "approved" or provider["user_id"] == g.user["id"]:
        abort(403)
    form = Form(request.form)
    details = form.long_text("details", "What do you need?", max_len=600)
    when = form.date("preferred_date", "Preferred date", max_days=180)
    form.must_accept("share", "Please agree to share your phone number so they can reply.")
    if not form.errors and too_many("book", 10, 86400, g.user["id"]):
        abort(429)
    if form.errors:
        for message in form.errors:
            flash(message, "error")
        return redirect(url_for(".detail", provider_id=provider_id))
    db.save("bookings", {"provider_id": provider_id, "customer_id": g.user["id"],
                         "details": details, "preferred_date": when,
                         "commission_rate": current_app.config["COMMISSION_RATE"]})
    notify(provider["user_id"], "You have a new booking request.", text_too=True)
    flash(t("Your booking request was sent."), "success")
    return redirect(url_for("account.dashboard"))


@bp.post("/<int:provider_id>/review")
@login_required()
@verified_required
def review(provider_id):
    get_visible(provider_id)
    if not db.one("SELECT 1 FROM bookings WHERE provider_id=? AND customer_id=? AND status='completed'",
                  (provider_id, g.user["id"])):
        abort(403)
    save_review("provider", provider_id)
    return redirect(url_for(".detail", provider_id=provider_id))
