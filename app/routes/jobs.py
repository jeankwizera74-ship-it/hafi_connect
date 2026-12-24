import sqlite3

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db
from ..constants import CATEGORIES, DISTRICTS, JOB_TYPES
from ..i18n import t
from ..notify import notify
from ..listing import featured_first, search
from ..security import verified_required, login_required, too_many
from ..validators import Form
from .main import LIVE_JOBS

bp = Blueprint("jobs", __name__, url_prefix="/jobs")

SELECT = ("SELECT j.*, b.name business_name, b.verified, b.user_id owner_id FROM jobs j "
          "JOIN businesses b ON b.id=j.business_id JOIN users u ON u.id=b.user_id")


@bp.get("/")
def index():
    result = search(SELECT, LIVE_JOBS, ["j.title", "j.description", "j.requirements", "b.name"],
                    featured_first("j"), "j")
    return render_template("jobs/index.html", **result)


@bp.get("/<int:job_id>")
def detail(job_id):
    job = db.one(f"{SELECT} WHERE j.id=?", (job_id,))
    if not job:
        abort(404)
    live = db.one(f"{SELECT} WHERE j.id=? AND {LIVE_JOBS}", (job_id,)) is not None
    owner = g.user and g.user["id"] == job["owner_id"]
    applied = g.user and db.one("SELECT 1 FROM applications WHERE job_id=? AND user_id=?",
                                (job_id, g.user["id"]))
    if not live and not owner and not applied and not (g.user and g.user["role"] == "admin"):
        abort(404)
    seeker = g.user and db.one("SELECT 1 FROM seekers WHERE user_id=?", (g.user["id"],))
    return render_template("jobs/detail.html", job=job, live=live, applied=applied, seeker=seeker)


@bp.post("/<int:job_id>/apply")
@login_required("worker")
@verified_required
def apply(job_id):
    if not db.one(f"{SELECT} WHERE j.id=? AND {LIVE_JOBS}", (job_id,)):
        abort(404)
    if not db.one("SELECT 1 FROM seekers WHERE user_id=?", (g.user["id"],)):
        flash(t("Create your job seeker profile before applying."), "info")
        return redirect(url_for("account.seeker"))
    form = Form(request.form)
    message = form.long_text("message", "Why are you a good fit?", max_len=1000)
    form.must_accept("share", "Please agree to share your profile and phone number with this employer.")
    if not form.errors and too_many("apply", 20, 86400, g.user["id"]):
        abort(429)
    if form.errors:
        for error in form.errors:
            flash(error, "error")
    else:
        try:
            db.save("applications", {"job_id": job_id, "user_id": g.user["id"], "message": message})
            flash(t("Your application was sent."), "success")
            owner = db.one("SELECT b.user_id FROM jobs j JOIN businesses b ON b.id=j.business_id WHERE j.id=?",
                           (job_id,))
            notify(owner["user_id"], "You have a new job application.")
        except sqlite3.IntegrityError:
            flash(t("You already applied for this job."), "info")
    return redirect(url_for(".detail", job_id=job_id))


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:job_id>/edit", methods=["GET", "POST"])
@login_required("business")
@verified_required
def edit(job_id=None):
    business = db.one("SELECT * FROM businesses WHERE user_id=?", (g.user["id"],))
    if not business or business["status"] != "approved":
        flash(t("Your business profile must be approved before you post jobs."), "info")
        return redirect(url_for("account.business"))
    job = None
    if job_id:
        job = db.one("SELECT * FROM jobs WHERE id=? AND business_id=?", (job_id, business["id"]))
        if not job:
            abort(404)
    errors = []
    if request.method == "POST":
        form = Form(request.form)
        data = {
            "title": form.text("title", "Job title", min_len=4, max_len=100),
            "category": form.choice("category", "Category", CATEGORIES),
            "district": form.choice("district", "District", DISTRICTS),
            "sector": form.text("sector", "Sector", required=False, max_len=60),
            "cell": form.text("cell", "Cell", required=False, max_len=60),
            "job_type": form.choice("job_type", "Job type", JOB_TYPES),
            "description": form.long_text("description", "Description", min_len=30),
            "requirements": form.long_text("requirements", "Requirements", required=False),
            "pay": form.text("pay", "Pay (optional)", required=False),
            "deadline": form.date("deadline", "Application deadline", max_days=90),
        }
        form.must_accept("no_fee", "Confirm that applicants will not be asked to pay anything.")
        if not form.errors and too_many("job", 10, 86400, g.user["id"]):
            form.errors.append(t("Too many attempts. Please try again later."))
        if not form.errors:
            data.update(status="pending", note=None)  # every change is checked again
            if job:
                db.save("jobs", data, "id", job_id)
            else:
                data["business_id"] = business["id"]
                db.save("jobs", data)
            flash(t("Job saved. It will appear after our team approves it."), "success")
            return redirect(url_for("account.dashboard"))
        errors = form.errors
    values = request.form if request.method == "POST" else (dict(job) if job else {})
    return render_template("jobs/edit.html", values=values, errors=errors, job=job)


@bp.post("/<int:job_id>/close")
@login_required("business")
def close(job_id):
    db.execute("UPDATE jobs SET status='closed' WHERE id=? AND business_id IN "
               "(SELECT id FROM businesses WHERE user_id=?)", (job_id, g.user["id"]))
    return redirect(url_for("account.dashboard"))
