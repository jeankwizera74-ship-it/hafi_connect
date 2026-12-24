"""Moderation, featured listings, adverts and account help. Admins only."""
import os
import secrets
import sqlite3
import tempfile
from datetime import date, timedelta

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db, totp
from ..constants import SCAM_WORDS
from ..listing import TABLES, like
from ..notify import notify
from .auth import authenticate
from ..security import login_required, too_many
from ..validators import ANY_PHONE_RE, Form, clean_phone

bp = Blueprint("admin", __name__, url_prefix="/admin")


def warnings(*texts):
    joined = " ".join(x or "" for x in texts).lower()
    return [word for word in SCAM_WORDS if word in joined]


@bp.get("/")
@login_required("admin")
def index():
    providers = db.query("SELECT p.*, u.full_name name, u.phone FROM providers p "
                         "JOIN users u ON u.id=p.user_id WHERE p.status='pending'")
    businesses = db.query("SELECT b.*, u.full_name owner, u.phone FROM businesses b "
                          "JOIN users u ON u.id=b.user_id WHERE b.status='pending'")
    jobs = db.query("SELECT j.*, b.name business_name FROM jobs j "
                    "JOIN businesses b ON b.id=j.business_id WHERE j.status='pending'")
    queue = [("provider", r, r["name"], f"{r['skills']}\n{r['description']}") for r in providers]
    queue += [("business", r, r["name"],
               f"{r['services']}\n{r['description']}\nOwner: {r['owner']} · TIN/Reg: {r['reg_number'] or '-'}")
              for r in businesses]
    queue += [("job", r, f"{r['title']} ({r['business_name']})",
               f"{r['description']}\n{r['requirements'] or ''}\nPay: {r['pay'] or '-'}") for r in jobs]
    products = db.query("SELECT m.id, m.title, m.description, m.price, m.unit, m.district, "
                        "m.photo IS NOT NULL has_photo, u.full_name owner, u.phone FROM products m "
                        "JOIN users u ON u.id=m.user_id WHERE m.status='pending'")
    queue += [("product", r, r["title"],
               f"{r['description']}\nRWF {r['price']} {r['unit'] or ''}\nSeller: {r['owner']} · {r['phone']}")
              for r in products]
    queue = [(kind, row, title, body, warnings(title, body)) for kind, row, title, body in queue]
    reports = db.query("SELECT r.*, u.full_name reporter, v.comment review_text, msg.body message_text, "
                       "s.full_name sender, s.phone sender_phone FROM reports r "
                       "JOIN users u ON u.id=r.reporter_id "
                       "LEFT JOIN reviews v ON r.target_type='review' AND v.id=r.target_id "
                       "LEFT JOIN messages msg ON r.target_type='message' AND msg.id=r.target_id "
                       "LEFT JOIN users s ON s.id=msg.sender_id WHERE r.status='open'")
    live = []
    for kind, sql in (
        ("provider", "SELECT p.id, u.full_name title, p.featured_until FROM providers p "
                     "JOIN users u ON u.id=p.user_id WHERE p.status='approved'"),
        ("business", "SELECT id, name title, featured_until, verified FROM businesses WHERE status='approved'"),
        ("job", "SELECT id, title, featured_until FROM jobs WHERE status='approved'"),
        ("product", "SELECT id, title, featured_until FROM products WHERE status='approved'"),
    ):
        live += [(kind, row) for row in db.query(sql + " ORDER BY 1 DESC LIMIT 50")]
    stats = db.one("SELECT (SELECT COUNT(*) FROM users) users, (SELECT COUNT(*) FROM bookings "
                   "WHERE status='completed') completed, (SELECT COALESCE(SUM(commission_amount),0) "
                   "FROM bookings) commission")
    ads = db.query("SELECT * FROM ads ORDER BY id DESC")
    people = [(u, db.query("SELECT id, kind FROM documents WHERE user_id=? ORDER BY kind", (u["id"],)))
              for u in db.query("SELECT u.*, v.ai_notes FROM verifications v JOIN users u "
                                "ON u.id=v.user_id WHERE v.status='pending'")]
    pending_photos = db.query("SELECT id, kind, target_id FROM photos WHERE status='pending'")
    return render_template("admin/index.html", photos=pending_photos, people=people, queue=queue, reports=reports, live=live,
                           stats=stats, ads=ads)


def table_for(kind):
    if kind not in TABLES or kind == "review":
        abort(404)
    return TABLES[kind]


@bp.post("/<kind>/<int:item_id>/<any(approve, reject):action>")
@login_required("admin")
def moderate(kind, item_id, action):
    status = "approved" if action == "approve" else "rejected"
    table = table_for(kind)
    db.save(table, {"status": status, "note": request.form.get("note", "")[:300]}, "id", item_id)
    owner = db.one("SELECT b.user_id FROM jobs j JOIN businesses b ON b.id=j.business_id WHERE j.id=?"
                   if kind == "job" else f"SELECT user_id FROM {table} WHERE id=?", (item_id,))
    if owner:
        notify(owner["user_id"], "Your listing was approved." if status == "approved"
               else "Your listing was not approved.")
    if kind == "job" and status == "approved":
        send_job_alerts(item_id)
    return redirect(url_for(".index"))


def send_job_alerts(job_id):
    """Tell job seekers whose alert matches, once per job."""
    job = db.one("SELECT * FROM jobs WHERE id=? AND deadline >= date('now','localtime')", (job_id,))
    if not job:
        return
    link = url_for("jobs.detail", job_id=job_id)
    for row in db.query(
            "SELECT a.user_id FROM alerts a JOIN users u ON u.id=a.user_id WHERE u.is_active=1 "
            "AND (a.category IS NULL OR a.category=?) AND (a.district IS NULL OR a.district=?) "
            "AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.user_id=a.user_id AND n.link=?)",
            (job["category"], job["district"], link)):
        notify(row["user_id"], "A new job matches your alert.", link)


@bp.post("/<kind>/<int:item_id>/feature")
@login_required("admin")
def feature(kind, item_id):
    days = request.form.get("days", "")
    until = None
    if days in ("7", "30", "90"):
        until = (date.today() + timedelta(days=int(days))).isoformat()
    db.save(table_for(kind), {"featured_until": until}, "id", item_id)
    return redirect(url_for(".index"))


@bp.post("/business/<int:item_id>/verify")
@login_required("admin")
def verify(item_id):
    db.execute("UPDATE businesses SET verified = 1 - verified WHERE id=?", (item_id,))
    return redirect(url_for(".index"))


@bp.post("/report/<int:report_id>/<any(dismiss, hide):action>")
@login_required("admin")
def report(report_id, action):
    row = db.one("SELECT * FROM reports WHERE id=?", (report_id,))
    if not row:
        abort(404)
    if action == "hide":
        if row["target_type"] == "message":
            db.execute("UPDATE messages SET body='[removed by a moderator]' WHERE id=?", (row["target_id"],))
        elif row["target_type"] == "review":
            db.execute("UPDATE reviews SET hidden=1 WHERE id=?", (row["target_id"],))
        else:
            db.execute(f"UPDATE {TABLES[row['target_type']]} SET status='rejected' WHERE id=?",
                       (row["target_id"],))
    db.execute("UPDATE reports SET status='closed' WHERE target_type=? AND target_id=?",
               (row["target_type"], row["target_id"]))
    return redirect(url_for(".index"))


@bp.post("/user")
@login_required("admin")
def user():
    phone = clean_phone(request.form.get("phone"), ANY_PHONE_RE)
    row = phone and db.one("SELECT * FROM users WHERE phone=? AND role!='admin'", (phone,))
    action = request.form.get("action")
    if not row:
        flash("No user with that phone number.", "error")
    elif action == "reset":
        temporary = secrets.token_urlsafe(9) + "a7"  # letters and numbers
        db.execute("UPDATE users SET password_hash=?, session_version=session_version+1 WHERE id=?",
                   (generate_password_hash(temporary), row["id"]))
        flash(f"Temporary password for {row['full_name']}: {temporary} (shown once)", "success")
    elif action in ("suspend", "restore"):
        db.execute("UPDATE users SET is_active=?, session_version=session_version+1 WHERE id=?",
                   (int(action == "restore"), row["id"]))
        flash(f"Done: {action} {row['full_name']}", "success")
    return redirect(url_for(".index"))


@bp.post("/ads")
@login_required("admin")
def add_ad():
    form = Form(request.form)
    data = {
        "title": form.text("title", "Title", max_len=80),
        "body": form.text("body", "Text", max_len=200),
        "url": form.text("url", "Link", max_len=300),
        "ends_on": form.date("ends_on", "End date"),
    }
    if data["url"] and not data["url"].startswith(("https://", "http://")):
        form.errors.append("Link must start with https://")
    if form.errors:
        for message in form.errors:
            flash(message, "error")
    else:
        db.save("ads", data)
    return redirect(url_for(".index"))


@bp.post("/ads/<int:ad_id>/delete")
@login_required("admin")
def delete_ad(ad_id):
    db.execute("DELETE FROM ads WHERE id=?", (ad_id,))
    return redirect(url_for(".index"))


@bp.post("/identity/<int:user_id>/<any(approve, reject):action>")
@login_required("admin")
def identity(user_id, action):
    status = "approved" if action == "approve" else "rejected"
    db.execute("UPDATE verifications SET status=?, note=? WHERE user_id=?",
               (status, request.form.get("note", "")[:300], user_id))
    notify(user_id, "Your identity was approved." if status == "approved"
           else "Your identity was not approved. Please send your documents again.", "/account/verify",
           text_too=True)
    return redirect(url_for(".index"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    errors = []
    if request.method == "POST":
        error = authenticate(request.form, admin_only=True)
        if not error:
            return redirect(url_for(".index"))
        errors = [error]
    elif g.user and g.user["role"] == "admin":
        return redirect(url_for(".index"))
    return render_template("admin/login.html", errors=errors)


@bp.post("/photo/<int:photo_id>/<any(approve, reject):action>")
@login_required("admin")
def photo(photo_id, action):
    if action == "approve":
        db.execute("UPDATE photos SET status='approved' WHERE id=?", (photo_id,))
    else:
        db.execute("DELETE FROM photos WHERE id=?", (photo_id,))
    return redirect(url_for(".index"))


# ---- users, statistics, fraud watch --------------------------------------
@bp.get("/users")
@login_required("admin")
def users():
    q = request.args.get("q", "").strip()[:80]
    page = request.args.get("page", "1")
    page = int(page) if page.isdecimal() and 0 < len(page) < 6 and int(page) else 1
    number = clean_phone(q, ANY_PHONE_RE) or q
    rows = db.query(
        "SELECT u.id, u.full_name, u.role, u.phone, u.district, u.is_active, u.premium_until, "
        "v.status verification FROM users u LEFT JOIN verifications v ON v.user_id=u.id "
        "WHERE u.full_name LIKE ? ESCAPE '\\' OR u.phone LIKE ? ESCAPE '\\' "
        "ORDER BY u.id DESC LIMIT 26 OFFSET ?", (like(q), like(number), (page - 1) * 25))
    return render_template("admin/users.html", rows=rows[:25], more=len(rows) > 25, page=page, q=q)


def count(sql, *args):
    return db.one(f"SELECT COUNT(*) n FROM {sql}", args)["n"]


@bp.get("/stats")
@login_required("admin")
def stats():
    money = db.one("SELECT COALESCE(SUM(amount),0) n FROM payments WHERE status='successful' "
                   "AND currency='RWF'")["n"]
    totals = [
        ("Customers", count("users WHERE role='customer'")),
        ("Workers", count("users WHERE role='worker'")),
        ("Businesses", count("users WHERE role='business'")),
        ("Identity checks waiting", count("verifications WHERE status='pending'")),
        ("Approved services", count("providers WHERE status='approved'")),
        ("Approved jobs", count("jobs WHERE status='approved'")),
        ("Market listings", count("products WHERE status='approved'")),
        ("Applications", count("applications")),
        ("Completed bookings", count("bookings WHERE status='completed'")),
        ("Private messages", count("messages")),
        ("Payments received (RWF)", money),
        ("Open reports", count("reports WHERE status='open'")),
    ]
    listings = ("SELECT contact_phone phone, user_id FROM providers UNION ALL "
                "SELECT contact_phone, user_id FROM businesses")
    scam = []
    for kind, sql in (("service", "SELECT id, description text FROM providers WHERE status='approved'"),
                      ("business", "SELECT id, description || ' ' || services text FROM businesses WHERE status='approved'"),
                      ("job", "SELECT id, title || ' ' || description || ' ' || COALESCE(requirements,'') text "
                              "FROM jobs WHERE status='approved'"),
                      ("product", "SELECT id, title || ' ' || description text FROM products WHERE status='approved'")):
        for row in db.query(sql):
            found = warnings(row["text"])
            if found:
                scam.append((f"{kind} #{row['id']}", ", ".join(found)))
    tables = [
        ("Most reported (open reports)", db.query(
            "SELECT target_type || ' #' || target_id, COUNT(*) || ' reports' FROM reports "
            "WHERE status='open' GROUP BY target_type, target_id ORDER BY COUNT(*) DESC LIMIT 10")),
        ("One contact phone used by several accounts", db.query(
            f"SELECT phone, COUNT(DISTINCT user_id) || ' accounts' FROM ({listings}) "
            "GROUP BY phone HAVING COUNT(DISTINCT user_id) > 1 LIMIT 20")),
        ("Approved listings with scam words", scam[:30]),
        ("Repeated failed logins (last 24 hours)", db.query(
            "SELECT substr(key, 12), COUNT(*) || ' attempts' FROM attempts WHERE key LIKE 'login-user:%' "
            "GROUP BY key HAVING COUNT(*) >= 4 ORDER BY COUNT(*) DESC LIMIT 20")),
        ("Refused identity checks", db.query(
            "SELECT u.full_name, u.phone, v.note FROM verifications v JOIN users u ON u.id=v.user_id "
            "WHERE v.status='rejected' LIMIT 20")),
        ("Recent admin actions (UTC)", db.query(
            "SELECT l.created_at, u.full_name, l.action FROM admin_log l "
            "LEFT JOIN users u ON u.id=l.admin_id ORDER BY l.id DESC LIMIT 30")),
    ]
    return render_template("admin/stats.html", totals=totals, tables=tables)


@bp.after_request
def record(response):
    """Keep a trail of what each admin changed."""
    if (request.method == "POST" and response.status_code < 400 and g.user
            and g.user["role"] == "admin" and request.endpoint != "admin.login"):
        action = " ".join(filter(None, [request.path, request.form.get("action"),
                                        request.form.get("days")]))
        if request.endpoint == "admin.user":
            number = clean_phone(request.form.get("phone"), ANY_PHONE_RE)
            target = db.one("SELECT id FROM users WHERE phone=?", (number,))
            action += f" user #{target['id']}" if target else ""
        db.execute("INSERT INTO admin_log (admin_id, action) VALUES (?,?)", (g.user["id"], action))
    return response


# ---- security code for admin logins ---------------------------------------
@bp.route("/security", methods=["GET", "POST"])
@login_required("admin")
def security():
    row = db.one("SELECT * FROM admin_2fa WHERE user_id=?", (g.user["id"],))
    if request.method == "POST":
        code = request.form.get("code", "").strip()
        secret = row["secret"] if row else session.get("new_secret")
        step = secret and totp.matching_step(secret, code, row["last_step"] if row else 0)
        if too_many("2fa", 6, 900, g.user["id"]):
            flash("Too many attempts. Wait 15 minutes.", "error")
        elif not step:
            flash("Wrong code. Wait for the next one and try again.", "error")
        elif row:
            db.execute("DELETE FROM admin_2fa WHERE user_id=?", (g.user["id"],))
            flash("Security code turned off.", "info")
        else:
            db.execute("INSERT INTO admin_2fa (user_id,secret,last_step) VALUES (?,?,?)",
                       (g.user["id"], secret, step))
            session.pop("new_secret", None)
            flash("Security code turned on. You will need it at your next login.", "success")
        return redirect(url_for(".security"))
    secret = None
    if not row:
        secret = session.setdefault("new_secret", totp.new_secret())
    return render_template("admin/security.html", enabled=bool(row), secret=secret)


@bp.post("/backup")
@login_required("admin")
def backup():
    """A copy of the database. Needs the security code on, a fresh code and the password."""
    row = db.one("SELECT * FROM admin_2fa WHERE user_id=?", (g.user["id"],))
    step = row and totp.matching_step(row["secret"], request.form.get("code", "").strip(), row["last_step"])
    if too_many("backup", 5, 3600, g.user["id"]):
        flash("Too many attempts. Try again in an hour.", "error")
    elif not step or not check_password_hash(g.user["password_hash"], request.form.get("password", "")[:128]):
        flash("Wrong password or code. Use a new code from the app.", "error")
    else:
        db.execute("UPDATE admin_2fa SET last_step=? WHERE user_id=?", (step, g.user["id"]))
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "backup.db")
            target = sqlite3.connect(path)
            db.get_db().backup(target)
            target.close()
            with open(path, "rb") as handle:
                data = handle.read()
        name = f"hafi-backup-{date.today().isoformat()}.db"
        return Response(data, mimetype="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename={name}"})
    return redirect(url_for(".security"))
