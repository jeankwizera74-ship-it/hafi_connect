"""Community marketplace: farm produce, goods and services offered by verified people."""
from flask import Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, url_for

from .. import db, identity
from ..constants import MARKET_KINDS
from ..i18n import t
from ..listing import featured_first, search
from ..locations import PROVINCES
from ..security import login_required, too_many, verified_required
from ..validators import Form

bp = Blueprint("market", __name__, url_prefix="/market")
SELECT = ("SELECT m.id, m.user_id, m.kind, m.title, m.description, m.price, m.unit, m.district, m.sector, "
          "m.cell, m.status, m.note, m.featured_until, m.photo IS NOT NULL has_photo, u.full_name "
          "FROM products m JOIN users u ON u.id=m.user_id")


def listing_limit(user):
    premium = (user["premium_until"] or "") >= db.one("SELECT date('now','localtime') d")["d"]
    return current_app.config["PREMIUM_LISTINGS" if premium else "FREE_LISTINGS"]


@bp.get("/")
def index():
    result = search(SELECT, "m.status='approved' AND u.is_active=1", ["m.title", "m.description"],
                    featured_first("m"), "m", category_column="m.kind", categories=MARKET_KINDS, price="m.price")
    return render_template("market/index.html", **result)


def get_visible(product_id):
    item = db.one(f"{SELECT} WHERE m.id=? AND u.is_active=1", (product_id,))
    if not item:
        abort(404)
    mine = g.user and (g.user["id"] == item["user_id"] or g.user["role"] == "admin")
    if item["status"] != "approved" and not mine:
        abort(404)
    return item


@bp.get("/<int:product_id>")
def detail(product_id):
    return render_template("market/detail.html", p=get_visible(product_id))


@bp.get("/<int:product_id>/photo")
def photo(product_id):
    get_visible(product_id)
    row = db.one("SELECT photo FROM products WHERE id=?", (product_id,))
    if not row["photo"]:
        abort(404)
    return Response(row["photo"], mimetype="image/jpeg")


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:product_id>/edit", methods=["GET", "POST"])
@login_required("customer", "worker", "business")
@verified_required
def edit(product_id=None):
    item = None
    if product_id:
        item = db.one("SELECT * FROM products WHERE id=? AND user_id=?", (product_id, g.user["id"]))
        if not item:
            abort(404)
    errors = []
    if request.method == "POST":
        form = Form(request.form)
        data = {
            "kind": form.choice("kind", "Type", MARKET_KINDS),
            "title": form.text("title", "Title", min_len=3, max_len=80),
            "description": form.long_text("description", "Description", min_len=10, max_len=1000),
            "price": form.number("price", "Price (RWF)", 0, 1_000_000_000),
            "unit": form.text("unit", "Unit (kg, piece, day)", required=False, min_len=1, max_len=20),
            "district": form.choice("district", "District", [d for ds in PROVINCES.values() for d in ds]),
            "sector": form.text("sector", "Sector", required=False, max_len=60),
            "cell": form.text("cell", "Cell", required=False, max_len=60),
        }
        upload = request.files.get("photo")
        if upload and upload.filename:
            cleaned = identity.read_photo(upload)
            score = identity.ai_score(cleaned[0]) if cleaned and not cleaned[1] else None
            if not cleaned:
                form.errors.append(t("Choose a JPG or PNG photo up to 5 MB."))
            elif cleaned[1] or (score is not None and score >= current_app.config["AI_LIMIT"]):
                form.errors.append(t(identity.AI_MESSAGE))
            else:
                data["photo"] = cleaned[0]
        active = db.one("SELECT COUNT(*) n FROM products WHERE user_id=? AND status IN ('pending','approved')",
                        (g.user["id"],))["n"]
        if (not item or item["status"] not in ("pending", "approved")) and active >= listing_limit(g.user):
            form.errors.append(t("You reached your limit of active listings."))
        if not form.errors and too_many("product", 15, 86400, g.user["id"]):
            form.errors.append(t("Too many attempts. Please try again later."))
        if not form.errors:
            data.update(status="pending", note=None)
            if item:
                db.save("products", data, "id", product_id)
            else:
                db.save("products", {**data, "user_id": g.user["id"]})
            flash(t("Saved. It will appear after our team approves it."), "success")
            return redirect(url_for(".mine"))
        errors = form.errors
    values = request.form if request.method == "POST" else (dict(item) if item else {"district": g.user["district"]})
    return render_template("market/edit.html", values=values, errors=errors, item=item)


@bp.get("/mine")
@login_required("customer", "worker", "business")
def mine():
    rows = db.query(f"{SELECT} WHERE m.user_id=? ORDER BY m.id DESC", (g.user["id"],))
    return render_template("market/mine.html", rows=rows, limit=listing_limit(g.user))


@bp.post("/<int:product_id>/<any(sold, delete):action>")
@login_required()
def change(product_id, action):
    sql = ("UPDATE products SET status='sold' WHERE id=? AND user_id=?" if action == "sold"
           else "DELETE FROM products WHERE id=? AND user_id=?")
    if db.execute(sql, (product_id, g.user["id"])).rowcount and action == "delete":
        for table in ("saved", "reports"):
            column = "kind" if table == "saved" else "target_type"
            db.execute(f"DELETE FROM {table} WHERE {column}='product' AND target_id=?", (product_id,))
    return redirect(url_for(".mine"))
