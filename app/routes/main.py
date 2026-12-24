from datetime import date

from flask import Blueprint, abort, g, make_response, redirect, render_template, request, session, url_for

from .. import db
from ..i18n import LANGUAGES
from ..listing import featured_first, save_report
from ..security import login_required, safe_next
from .market import SELECT as PRODUCTS

bp = Blueprint("main", __name__)

LIVE_JOBS = ("j.status='approved' AND j.deadline >= date('now','localtime') "
             "AND b.status='approved' AND u.is_active=1")


@bp.get("/")
def home():
    jobs = db.query(
        "SELECT j.*, b.name business_name, b.verified FROM jobs j "
        "JOIN businesses b ON b.id=j.business_id JOIN users u ON u.id=b.user_id "
        f"WHERE {LIVE_JOBS} ORDER BY {featured_first('j')} LIMIT 4")
    businesses = db.query(
        "SELECT b.*, u.premium_until FROM businesses b JOIN users u ON u.id=b.user_id "
        f"WHERE b.status='approved' AND u.is_active=1 ORDER BY {featured_first('b')} LIMIT 4")
    ad = db.one("SELECT * FROM ads WHERE active=1 AND ends_on>=? ORDER BY RANDOM() LIMIT 1",
                (date.today().isoformat(),))
    products = db.query(f"{PRODUCTS} WHERE m.status='approved' AND u.is_active=1 "
                        f"ORDER BY {featured_first('m')} LIMIT 4")
    near = None
    if g.user and g.user["district"]:
        here = (g.user["district"],)
        near = {key: db.one(f"SELECT COUNT(*) n FROM {source} AND {prefix}.district=?", here)["n"]
                for key, prefix, source in (
                    ("services", "p", "providers p JOIN users u ON u.id=p.user_id WHERE p.status='approved' AND u.is_active=1"),
                    ("jobs", "j", f"jobs j JOIN businesses b ON b.id=j.business_id JOIN users u ON u.id=b.user_id WHERE {LIVE_JOBS}"),
                    ("businesses", "b", "businesses b JOIN users u ON u.id=b.user_id WHERE b.status='approved' AND u.is_active=1"),
                    ("market", "m", "products m JOIN users u ON u.id=m.user_id WHERE m.status='approved' AND u.is_active=1"))}
    return render_template("home.html", jobs=jobs, businesses=businesses, products=products, near=near, ad=ad)


@bp.get("/search")
def search():
    target = {"jobs": "jobs.index", "businesses": "businesses.index",
              "market": "market.index"}.get(
        request.args.get("type"), "services.index")
    return redirect(url_for(target, q=request.args.get("q", ""),
                            district=request.args.get("district", "")))


@bp.get("/lang/<code>")
def set_language(code):
    if code not in LANGUAGES:
        abort(404)
    session["lang"] = code
    back = request.args.get("next")
    response = make_response(redirect(safe_next(back) if back else url_for("main.home")))
    response.set_cookie("lang", code, max_age=31536000, samesite="Lax")
    return response


@bp.post("/report/<kind>/<int:target_id>")
@login_required()
def report(kind, target_id):
    if kind == "message":  # has its own, stricter, address
        abort(404)
    save_report(kind, target_id)
    return redirect(safe_next(request.form.get("back")))


@bp.get("/<any(safety, privacy, terms, pricing):page>")
def page(page):
    return render_template(f"pages/{page}.html")


@bp.get("/healthz")
def health():
    db.one("SELECT 1")
    return "ok"
