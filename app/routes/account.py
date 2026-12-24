"""Dashboard and everything a signed-in user manages about themselves."""
import io
import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db
from ..identity import check_photos, read_document, read_uploads, save_documents, verification
from ..notify import notify
from ..constants import CATEGORIES, DISTRICTS
from ..i18n import t
from ..security import verified_required, login_required, login_user, too_many
from ..validators import Form, strong_password

bp = Blueprint("account", __name__, url_prefix="/account")


@bp.get("/")
@login_required()
def dashboard():
    uid = g.user["id"]
    data = {
        "my_bookings": db.query(
            "SELECT k.*, u.full_name name, p.contact_phone phone, p.contact_consent consent "
            "FROM bookings k JOIN providers p ON p.id=k.provider_id JOIN users u ON u.id=p.user_id "
            "WHERE k.customer_id=? ORDER BY k.id DESC", (uid,)),
        "my_enquiries": db.query(
            "SELECT e.*, b.name FROM enquiries e JOIN businesses b ON b.id=e.business_id "
            "WHERE e.user_id=? ORDER BY e.id DESC", (uid,)),
    }
    if g.user["role"] == "worker":
        data["provider"] = db.one("SELECT * FROM providers WHERE user_id=?", (uid,))
        data["seeker"] = db.one("SELECT * FROM seekers WHERE user_id=?", (uid,))
        data["requests"] = db.query(
            "SELECT k.*, u.full_name name, u.phone FROM bookings k "
            "JOIN providers p ON p.id=k.provider_id JOIN users u ON u.id=k.customer_id "
            "WHERE p.user_id=? ORDER BY k.id DESC", (uid,))
        data["applications"] = db.query(
            "SELECT a.*, j.title, b.name FROM applications a JOIN jobs j ON j.id=a.job_id "
            "JOIN businesses b ON b.id=j.business_id WHERE a.user_id=? ORDER BY a.id DESC", (uid,))
    if g.user["role"] == "business":
        business = db.one("SELECT * FROM businesses WHERE user_id=?", (uid,))
        data["business"] = business
        if business:
            data["jobs"] = db.query("SELECT * FROM jobs WHERE business_id=? ORDER BY id DESC",
                                    (business["id"],))
            data["applicants"] = db.query(
                "SELECT a.*, j.title, u.full_name name, u.phone, u.district, s.headline, s.skills, "
                "s.experience, s.education FROM applications a JOIN jobs j ON j.id=a.job_id "
                "JOIN users u ON u.id=a.user_id LEFT JOIN seekers s ON s.user_id=u.id "
                "WHERE j.business_id=? AND u.is_active=1 ORDER BY a.id DESC", (business["id"],))
            data["enquiries"] = db.query(
                "SELECT e.*, u.full_name name, u.phone FROM enquiries e "
                "JOIN users u ON u.id=e.user_id WHERE e.business_id=? ORDER BY e.id DESC",
                (business["id"],))
    data["identity"] = verification(uid)
    return render_template("account/dashboard.html", **data)


@bp.route("/profile", methods=["GET", "POST"])
@login_required()
def profile():
    errors = []
    if request.method == "POST":
        form = Form(request.form)
        data = {
            "full_name": form.text("full_name", "Full name", min_len=3, max_len=80),
            "email": form.email("email", "Email (optional)"),
            "district": form.choice("district", "District", DISTRICTS),
        }
        if not form.errors:
            try:
                db.save("users", data, "id", g.user["id"])
                if data["full_name"] != g.user["full_name"]:  # the ID must match the name
                    db.execute("UPDATE verifications SET status='pending' WHERE user_id=?",
                               (g.user["id"],))
                flash(t("Saved."), "success")
                return redirect(url_for(".profile"))
            except sqlite3.IntegrityError:
                form.errors.append(t("This phone number or email already has an account."))
        errors = form.errors
    values = request.form if request.method == "POST" else dict(g.user)
    return render_template("account/profile.html", values=values, errors=errors)


def _password_ok():
    if too_many("password", 6, 900, g.user["id"]):
        return False
    return check_password_hash(g.user["password_hash"], request.form.get("current", "")[:128])


@bp.post("/password")
@login_required()
def password():
    new = request.form.get("password", "")
    if not _password_ok():
        flash(t("Your current password is not correct."), "error")
    elif not strong_password(new):
        flash(t("Use 8 characters or more, with both letters and numbers."), "error")
    else:
        db.execute("UPDATE users SET password_hash=?, session_version=session_version+1 WHERE id=?",
                   (generate_password_hash(new), g.user["id"]))
        login_user(db.one("SELECT * FROM users WHERE id=?", (g.user["id"],)))
        flash(t("Password changed."), "success")
    return redirect(url_for(".profile"))


@bp.post("/delete")
@login_required("customer", "worker", "business")
def delete():
    if not _password_ok():
        flash(t("Your current password is not correct."), "error")
        return redirect(url_for(".profile"))
    delete_user(g.user["id"])
    session.clear()
    flash(t("Your account and data were deleted."), "info")
    return redirect(url_for("main.home"))


def delete_user(uid):
    """Reviews and reports point at listings without a foreign key, so clear them first."""
    for kind, table in (("provider", "providers"), ("business", "businesses")):
        for target in ("reviews", "reports"):
            db.execute(f"DELETE FROM {target} WHERE target_type=? AND target_id IN "
                       f"(SELECT id FROM {table} WHERE user_id=?)", (kind, uid))
    db.execute("DELETE FROM reports WHERE target_type='job' AND target_id IN (SELECT j.id FROM jobs j "
               "JOIN businesses b ON b.id=j.business_id WHERE b.user_id=?)", (uid,))
    for kind, table in (("provider", "providers"), ("business", "businesses")):
        db.execute(f"DELETE FROM photos WHERE kind=? AND target_id IN (SELECT id FROM {table} WHERE user_id=?)",
                   (kind, uid))
    for table, column in (("saved", "kind"), ("reports", "target_type")):
        db.execute(f"DELETE FROM {table} WHERE {column}='product' AND target_id IN "
                   "(SELECT id FROM products WHERE user_id=?)", (uid,))
    db.execute("DELETE FROM reports WHERE target_type='message' AND target_id IN "
               "(SELECT id FROM messages WHERE sender_id=? OR recipient_id=?)", (uid, uid))
    db.execute("UPDATE payments SET phone=NULL WHERE user_id=?", (uid,))
    db.execute("DELETE FROM users WHERE id=?", (uid,))


@bp.route("/provider", methods=["GET", "POST"])
@login_required("worker")
@verified_required
def provider():
    current = db.one("SELECT * FROM providers WHERE user_id=?", (g.user["id"],))
    errors = []
    if request.method == "POST":
        form = Form(request.form)
        data = {
            "category": form.choice("category", "Category", CATEGORIES),
            "skills": form.text("skills", "Skills", min_len=3, max_len=200),
            "district": form.choice("district", "District", DISTRICTS),
            "sector": form.text("sector", "Sector", required=False, max_len=60),
            "cell": form.text("cell", "Cell", required=False, max_len=60),
            "description": form.long_text("description", "Description", min_len=20, max_len=1000),
            "contact_phone": form.phone("contact_phone", "Contact phone"),
            "whatsapp": form.phone("whatsapp", "WhatsApp (optional)", required=False),
            "contact_consent": form.must_accept("contact_consent", "Give permission to show your contacts."),
        }
        if not form.errors:
            data.update(status="pending", note=None)
            if current:
                db.save("providers", data, "id", current["id"])
            else:
                db.save("providers", {**data, "user_id": g.user["id"]})
            flash(t("Saved. Your profile will appear after our team approves it."), "success")
            return redirect(url_for(".dashboard"))
        errors = form.errors
    values = request.form if request.method == "POST" else (
        dict(current) if current else {"contact_phone": g.user["phone"], "district": g.user["district"]})
    return render_template("account/provider.html", values=values, errors=errors)


@bp.route("/seeker", methods=["GET", "POST"])
@login_required("worker")
def seeker():
    current = db.one("SELECT * FROM seekers WHERE user_id=?", (g.user["id"],))
    errors = []
    if request.method == "POST":
        form = Form(request.form)
        data = {
            "headline": form.text("headline", "Job you are looking for", min_len=3, max_len=100),
            "skills": form.text("skills", "Skills", min_len=3, max_len=200),
            "experience": form.long_text("experience", "Experience", required=False, min_len=3),
            "education": form.text("education", "Education", required=False, max_len=200),
        }
        if not form.errors:
            if current:
                db.save("seekers", data, "user_id", g.user["id"])
            else:
                db.save("seekers", {**data, "user_id": g.user["id"]})
            flash(t("Saved."), "success")
            return redirect(url_for(".dashboard"))
        errors = form.errors
    values = request.form if request.method == "POST" else (dict(current) if current else {})
    return render_template("account/seeker.html", values=values, errors=errors)


@bp.route("/business", methods=["GET", "POST"])
@login_required("business")
@verified_required
def business():
    current = db.one("SELECT * FROM businesses WHERE user_id=?", (g.user["id"],))
    errors = []
    if request.method == "POST":
        form = Form(request.form)
        data = {
            "name": form.text("name", "Business name", min_len=3, max_len=100),
            "category": form.choice("category", "Category", CATEGORIES),
            "district": form.choice("district", "District", DISTRICTS),
            "sector": form.text("sector", "Sector", required=False, max_len=60),
            "cell": form.text("cell", "Cell", required=False, max_len=60),
            "description": form.long_text("description", "Description", min_len=20, max_len=1000),
            "services": form.text("services", "Services or products", min_len=3, max_len=300),
            "contact_phone": form.phone("contact_phone", "Contact phone"),
            "whatsapp": form.phone("whatsapp", "WhatsApp (optional)", required=False),
            "contact_email": form.email("contact_email", "Email (optional)"),
            "reg_number": form.text("reg_number", "TIN or registration number (optional)",
                                    required=False, max_len=30),
            "contact_consent": form.must_accept("contact_consent", "Give permission to show your contacts."),
        }
        if not form.errors:
            data.update(status="pending", verified=0, note=None)
            if current:
                db.save("businesses", data, "id", current["id"])
            else:
                db.save("businesses", {**data, "user_id": g.user["id"]})
            flash(t("Saved. Your business will appear after our team approves it."), "success")
            return redirect(url_for(".dashboard"))
        errors = form.errors
    values = request.form if request.method == "POST" else (
        dict(current) if current else {"contact_phone": g.user["phone"], "district": g.user["district"]})
    return render_template("account/business.html", values=values, errors=errors)


@bp.post("/booking/<int:booking_id>/<action>")
@login_required()
def booking(booking_id, action):
    row = db.one("SELECT k.*, p.user_id provider_user FROM bookings k "
                 "JOIN providers p ON p.id=k.provider_id WHERE k.id=?", (booking_id,))
    if not row:
        abort(404)
    is_provider = row["provider_user"] == g.user["id"]
    is_customer = row["customer_id"] == g.user["id"]
    allowed = {
        ("accept", "requested"): is_provider,
        ("decline", "requested"): is_provider,
        ("cancel", "requested"): is_customer,
        ("cancel", "accepted"): is_customer,
        ("complete", "accepted"): is_customer,  # the customer confirms, then may review
    }
    if not allowed.get((action, row["status"])):
        abort(403)
    changes = {"status": {"accept": "accepted", "decline": "declined", "cancel": "cancelled",
                          "complete": "completed"}[action]}
    if action == "complete":
        form = Form(request.form)
        price = form.number("price", "Amount paid (RWF)", 0, 100_000_000)
        if form.errors:
            flash(form.errors[0], "error")
            return redirect(url_for(".dashboard"))
        changes["price"] = price
        changes["commission_amount"] = round(price * row["commission_rate"])
    db.save("bookings", changes, "id", booking_id)
    other = row["customer_id"] if is_provider else row["provider_user"]
    notify(other, {"accept": "Your booking was accepted.", "decline": "Your booking was declined.",
                   "cancel": "A booking was cancelled.", "complete": "A booking was marked completed."}[action])
    flash(t("Saved."), "success")
    return redirect(url_for(".dashboard"))


@bp.post("/application/<int:application_id>/<any(shortlisted, interview, hired, rejected):status>")
@login_required("business")
def application(application_id, status):
    db.execute("UPDATE applications SET status=? WHERE id=? AND job_id IN (SELECT j.id FROM jobs j "
               "JOIN businesses b ON b.id=j.business_id WHERE b.user_id=?)",
               (status, application_id, g.user["id"]))
    applicant = db.one("SELECT a.user_id FROM applications a JOIN jobs j ON j.id=a.job_id JOIN businesses b "
                       "ON b.id=j.business_id WHERE a.id=? AND b.user_id=?", (application_id, g.user["id"]))
    if applicant:
        notify(applicant["user_id"], "Your job application was updated.")
    return redirect(url_for(".dashboard"))


@bp.post("/enquiry/<int:enquiry_id>/reply")
@login_required("business")
@verified_required
def reply(enquiry_id):
    form = Form(request.form)
    text = form.long_text("reply", "Reply", min_len=2, max_len=600)
    if form.errors:
        flash(form.errors[0], "error")
    else:
        db.execute("UPDATE enquiries SET reply=? WHERE id=? AND business_id IN "
                   "(SELECT id FROM businesses WHERE user_id=?)", (text, enquiry_id, g.user["id"]))
        sender = db.one("SELECT e.user_id FROM enquiries e JOIN businesses b ON b.id=e.business_id "
                        "WHERE e.id=? AND b.user_id=?", (enquiry_id, g.user["id"]))
        if sender:
            notify(sender["user_id"], "A business replied to your message.")
    return redirect(url_for(".dashboard"))


@bp.route("/verify", methods=["GET", "POST"])
@login_required("customer", "worker", "business")
def verify():
    errors = []
    current = verification(g.user["id"])
    if request.method == "POST":
        if current and current["status"] == "approved":
            abort(403)
        form = Form(request.form)
        form.must_accept("id_consent", "Agree to the identity check to continue.")
        found = read_uploads(request.files, form, g.user["role"] == "worker")
        if not form.errors and too_many("verify", 5, 86400, g.user["id"]):
            form.errors.append(t("Too many attempts. Please try again later."))
        notes = "" if form.errors else check_photos(found, form)
        if not form.errors:
            save_documents(g.user["id"], found, notes)
            flash(t("Documents received. Our team will check them."), "success")
            return redirect(url_for(".dashboard"))
        errors = form.errors
    return render_template("account/verify.html", identity=current, errors=errors)


@bp.get("/file/<int:doc_id>")
@login_required()
def document(doc_id):
    """Private files: only their owner and moderators can open them."""
    row = db.one("SELECT * FROM documents WHERE id=?", (doc_id,))
    if not row or (row["user_id"] != g.user["id"] and g.user["role"] != "admin"):
        abort(404)
    pdf = row["mime"] == "application/pdf"
    return send_file(io.BytesIO(read_document(row)), mimetype=row["mime"], as_attachment=pdf,
                     download_name=f"cv-{row['user_id']}.pdf" if pdf else f"{row['kind']}.jpg")
