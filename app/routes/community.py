"""Saved items, private messages, job alerts and downloading your own data."""
import json

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .. import db
from ..constants import CATEGORIES
from ..i18n import t
from ..listing import save_report
from ..locations import PROVINCES
from ..notify import notify
from ..security import login_required, safe_next, too_many, verified_required
from ..validators import Form

bp = Blueprint("community", __name__, url_prefix="/account")

SAVABLE = {
    "job": ("jobs.detail", "job_id", "SELECT id, title name FROM jobs WHERE status='approved' AND id=?"),
    "business": ("businesses.detail", "business_id",
                 "SELECT id, name FROM businesses WHERE status='approved' AND id=?"),
    "provider": ("services.detail", "provider_id", "SELECT p.id, u.full_name name FROM providers p "
                 "JOIN users u ON u.id=p.user_id WHERE p.status='approved' AND p.id=?"),
    "product": ("market.detail", "product_id", "SELECT id, title name FROM products WHERE status='approved' AND id=?"),
}


@bp.post("/save/<any(job, business, provider, product):kind>/<int:target_id>")
@login_required()
def toggle_saved(kind, target_id):
    key = (g.user["id"], kind, target_id)
    if not db.execute("DELETE FROM saved WHERE user_id=? AND kind=? AND target_id=?", key).rowcount:
        if not db.one(SAVABLE[kind][2], (target_id,)):
            abort(404)
        db.execute("INSERT INTO saved (user_id,kind,target_id) VALUES (?,?,?)", key)
        flash(t("Saved."), "success")
    return redirect(safe_next(request.form.get("back")))


@bp.get("/saved")
@login_required()
def saved():
    items = []
    for row in db.query("SELECT kind, target_id FROM saved WHERE user_id=?", (g.user["id"],)):
        endpoint, argument, sql = SAVABLE[row["kind"]]
        found = db.one(sql, (row["target_id"],))
        if found:
            items.append((row["kind"], found["name"], url_for(endpoint, **{argument: found["id"]})))
    return render_template("account/saved.html", items=items)


# ---- messages -----------------------------------------------------------
def _blocked(a, b):
    return db.one("SELECT 1 FROM blocks WHERE (user_id=? AND blocked_id=?) OR (user_id=? AND blocked_id=?)",
                  (a, b, b, a)) is not None


def _may_talk(other_id):
    """Only reply to an existing conversation, or contact the seller of a public listing."""
    me = g.user["id"]
    return db.one(
        "SELECT 1 FROM messages WHERE (sender_id=? AND recipient_id=?) OR (sender_id=? AND recipient_id=?) "
        "UNION SELECT 1 FROM products WHERE user_id=? AND status='approved'",
        (me, other_id, other_id, me, other_id)) is not None


@bp.get("/messages")
@login_required()
def inbox():
    me = g.user["id"]
    rows = db.query(
        "SELECT u.id, u.full_name, MAX(m.id) last, "
        "SUM(CASE WHEN m.recipient_id=? AND m.seen=0 THEN 1 ELSE 0 END) unread "
        "FROM messages m JOIN users u ON u.id = CASE WHEN m.sender_id=? THEN m.recipient_id ELSE m.sender_id END "
        "WHERE m.sender_id=? OR m.recipient_id=? GROUP BY u.id ORDER BY last DESC", (me, me, me, me))
    return render_template("account/inbox.html", rows=rows)


@bp.route("/messages/<int:other_id>", methods=["GET", "POST"])
@login_required()
@verified_required
def thread(other_id):
    other = db.one("SELECT id, full_name FROM users WHERE id=? AND is_active=1", (other_id,))
    if not other or other_id == g.user["id"] or not _may_talk(other_id):
        abort(404)
    me = g.user["id"]
    blocked = _blocked(me, other_id)
    if request.method == "POST":
        if request.form.get("action") == "block":
            db.execute("INSERT OR IGNORE INTO blocks VALUES (?,?)", (me, other_id))
            flash(t("This person can no longer message you."), "info")
            return redirect(url_for(".inbox"))
        if blocked:
            abort(403)
        form = Form(request.form)
        body = form.long_text("body", "Your message", min_len=1, max_len=600)
        if form.errors:
            flash(form.errors[0], "error")
        elif too_many("message", 40, 3600, me):
            abort(429)
        else:
            db.save("messages", {"sender_id": me, "recipient_id": other_id, "body": body})
            notify(other_id, "You have a new private message.", url_for(".thread", other_id=me))
        return redirect(url_for(".thread", other_id=other_id))
    db.execute("UPDATE messages SET seen=1 WHERE sender_id=? AND recipient_id=?", (other_id, me))
    rows = db.query("SELECT * FROM messages WHERE (sender_id=? AND recipient_id=?) OR "
                    "(sender_id=? AND recipient_id=?) ORDER BY id DESC LIMIT 100", (me, other_id, other_id, me))
    return render_template("account/thread.html", other=other, rows=rows[::-1], blocked=blocked)


@bp.post("/messages/report/<int:message_id>")
@login_required()
def report_message(message_id):
    """Only the person who received a message can report it."""
    row = db.one("SELECT sender_id FROM messages WHERE id=? AND recipient_id=?", (message_id, g.user["id"]))
    if not row:
        abort(404)
    save_report("message", message_id)
    return redirect(url_for(".thread", other_id=row["sender_id"]))


# ---- job alerts ---------------------------------------------------------
@bp.route("/alerts", methods=["GET", "POST"])
@login_required("worker")
def alerts():
    districts = [d for ds in PROVINCES.values() for d in ds]
    if request.method == "POST":
        if request.form.get("action") == "stop":
            db.execute("DELETE FROM alerts WHERE user_id=?", (g.user["id"],))
        else:
            category, district = request.form.get("category"), request.form.get("district")
            db.execute("INSERT OR REPLACE INTO alerts VALUES (?,?,?)",
                       (g.user["id"], category if category in CATEGORIES else None,
                        district if district in districts else None))
        flash(t("Saved."), "success")
        return redirect(url_for(".alerts"))
    return render_template("account/alerts.html",
                           alert=db.one("SELECT * FROM alerts WHERE user_id=?", (g.user["id"],)))


# ---- your data ------------------------------------------------------------
@bp.get("/export")
@login_required()
def export():
    """A copy of what the site holds about you (files can be viewed on the verify page)."""
    uid = g.user["id"]
    tables = {"providers": "user_id", "seekers": "user_id", "businesses": "user_id", "applications": "user_id",
              "bookings": "customer_id", "enquiries": "user_id", "reviews": "user_id", "reports": "reporter_id",
              "products": "user_id", "messages": "sender_id", "payments": "user_id", "saved": "user_id",
              "alerts": "user_id", "notifications": "user_id"}
    data = {"account": {k: g.user[k] for k in ("full_name", "phone", "email", "district", "role", "created_at")}}
    for table, column in tables.items():
        data[table] = [{k: row[k] for k in row.keys() if k not in ("photo",)}
                       for row in db.query(f"SELECT * FROM {table} WHERE {column}=?", (uid,))]
    return Response(json.dumps(data, indent=2, ensure_ascii=False), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=my-hafi-data.json"})
