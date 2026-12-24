from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db
from ..i18n import t
from ..notify import notify
from ..listing import featured_first, reviews_for, save_review, search
from ..security import verified_required, login_required, too_many
from ..validators import Form

bp = Blueprint("businesses", __name__, url_prefix="/businesses")

SELECT = ("SELECT b.*, (SELECT ROUND(AVG(rating),1) FROM reviews WHERE target_type='business' "
          "AND target_id=b.id AND hidden=0) rating, u.premium_until FROM businesses b "
          "JOIN users u ON u.id=b.user_id")


@bp.get("/")
def index():
    result = search(SELECT, "b.status='approved' AND u.is_active=1",
                    ["b.name", "b.services", "b.description", "b.sector"], featured_first("b"), "b")
    return render_template("businesses/index.html", **result)


def get_visible(business_id):
    business = db.one(f"{SELECT} WHERE b.id=? AND u.is_active=1", (business_id,))
    if not business:
        abort(404)
    owner = g.user and g.user["id"] == business["user_id"]
    if business["status"] != "approved" and not owner and not (g.user and g.user["role"] == "admin"):
        abort(404)
    return business


def has_contacted(business_id):
    return bool(g.user and db.one("SELECT 1 FROM enquiries WHERE business_id=? AND user_id=?",
                                  (business_id, g.user["id"])))


@bp.get("/<int:business_id>")
def detail(business_id):
    business = get_visible(business_id)
    reviews, average = reviews_for("business", business_id)
    jobs = db.query("SELECT id, title, district FROM jobs WHERE business_id=? AND status='approved' "
                    "AND deadline >= date('now','localtime')", (business_id,))
    return render_template("businesses/detail.html", b=business, reviews=reviews, average=average,
                           jobs=jobs, can_review=has_contacted(business_id))


@bp.post("/<int:business_id>/contact")
@login_required()
@verified_required
def contact(business_id):
    business = get_visible(business_id)
    if business["status"] != "approved" or business["user_id"] == g.user["id"]:
        abort(403)
    form = Form(request.form)
    message = form.long_text("message", "Your message", max_len=600)
    form.must_accept("share", "Please agree to share your phone number so they can reply.")
    if not form.errors and too_many("enquiry", 10, 86400, g.user["id"]):
        abort(429)
    if form.errors:
        for error in form.errors:
            flash(error, "error")
    else:
        db.save("enquiries", {"business_id": business_id, "user_id": g.user["id"], "message": message})
        notify(business["user_id"], "You have a new message from a customer.")
        flash(t("Your message was sent."), "success")
    return redirect(url_for(".detail", business_id=business_id))


@bp.post("/<int:business_id>/review")
@login_required()
@verified_required
def review(business_id):
    business = get_visible(business_id)
    if business["user_id"] == g.user["id"] or not has_contacted(business_id):
        abort(403)
    save_review("business", business_id)
    return redirect(url_for(".detail", business_id=business_id))
