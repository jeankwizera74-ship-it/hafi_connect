"""Command line tools:  flask --app run create-admin | seed-demo | backup"""
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone

import click
from flask import current_app
from werkzeug.security import generate_password_hash

from . import db, payments
from .validators import clean_phone, strong_password


def _user(role, name, phone, password, district):
    user_id = db.save("users", {
        "role": role, "full_name": name, "phone": phone, "district": district,
        "password_hash": generate_password_hash(password),
        "consent_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    if role != "admin":  # sample accounts count as verified
        db.execute("INSERT INTO verifications (user_id,status) VALUES (?,'approved')", (user_id,))
        db.execute("INSERT INTO phone_checks (user_id,verified) VALUES (?,1)", (user_id,))
    return user_id


def init_app(app):
    @app.cli.command("create-admin")
    @click.option("--name", prompt="Full name")
    @click.option("--phone", prompt="Phone (07...)")
    @click.password_option()
    def create_admin(name, phone, password):
        """Create a moderator account."""
        number = clean_phone(phone)
        if not number or len(password) < 12 or not strong_password(password):
            raise click.ClickException("Use a Rwandan mobile number and a password of 12+ characters with letters and numbers.")
        try:
            _user("admin", name, number, password, "Gasabo")
        except sqlite3.IntegrityError:
            raise click.ClickException("That phone number is already registered.")
        click.echo("Admin created. Log in on the website, then open /admin/")

    @app.cli.command("admin-2fa-off")
    @click.option("--phone", prompt="Admin phone (07...)")
    def admin_2fa_off(phone):
        """Recovery: remove the security code if the authenticator phone is lost."""
        changed = db.execute("DELETE FROM admin_2fa WHERE user_id IN (SELECT id FROM users WHERE phone=? "
                             "AND role='admin')", (clean_phone(phone),)).rowcount
        click.echo("Security code removed." if changed else "No security code found for that number.")

    @app.cli.command("seed-demo")
    def seed_demo():
        """Add clearly-labelled sample data for LOCAL testing only."""
        if current_app.config["PRODUCTION"]:
            raise click.ClickException("Demo data is blocked in production.")
        if db.one("SELECT 1 FROM users WHERE phone LIKE '+25070000%'"):
            raise click.ClickException("Demo data already exists.")
        seed(secrets.token_urlsafe(9) + "a7", click.echo)

    @app.cli.command("check-payments")
    def check_payments():
        """Re-check pending Mobile Money payments (run every few minutes on the server)."""
        for row in db.query("SELECT * FROM payments WHERE status='pending'"):
            click.echo(f"{row['id']}: {payments.refresh(row)}")

    @app.cli.command("backup")
    def backup():
        """Copy the database safely while the site is running."""
        folder = os.path.join(os.path.dirname(current_app.config["DATABASE"]), "backups")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"hafi-{datetime.now():%Y%m%d-%H%M%S}.db")
        target = sqlite3.connect(path)
        db.get_db().backup(target)
        target.close()
        click.echo(path)


def seed(password, echo=lambda _: None):
    """070 is used so demo numbers cannot pass for real registrations."""
    people = [
        ("electrician", "Demo Electrician", "Gasabo", "House wiring, solar, repairs"),
        ("plumber", "Demo Plumber", "Kicukiro", "Pipes, water tanks, leaks"),
        ("tailor", "Demo Tailor", "Musanze", "Uniforms, dresses, alterations"),
    ]
    for i, (category, name, district, skills) in enumerate(people, 1):
        uid = _user("worker", name, f"+25070000000{i}", password, district)
        db.save("providers", {
            "user_id": uid, "category": category, "skills": skills, "district": district,
            "description": "SAMPLE profile for testing. This is not a real person.",
            "contact_phone": f"+25070000000{i}", "contact_consent": 1, "status": "approved"})
    owner = _user("business", "Demo Owner", "+250700000004", password, "Nyarugenge")
    business = db.save("businesses", {
        "user_id": owner, "name": "Demo Hardware Shop", "category": "retail", "district": "Nyarugenge",
        "description": "SAMPLE business for testing. This is not a real shop.",
        "services": "Tools, cement, paint", "contact_phone": "+250700000004",
        "contact_consent": 1, "status": "approved",
        "featured_until": (date.today() + timedelta(days=30)).isoformat()})
    db.save("jobs", {
        "business_id": business, "title": "Shop Assistant (sample)", "category": "retail",
        "district": "Nyarugenge", "job_type": "full_time",
        "description": "SAMPLE job for testing. Serve customers and keep the stock list.",
        "deadline": (date.today() + timedelta(days=30)).isoformat(), "status": "approved"})
    _user("customer", "Demo Customer", "+250700000005", password, "Gasabo")
    echo("Demo data added. Log in with 0700000001 (worker), 0700000004 (business) "
         "or 0700000005 (customer).")
    echo(f"Password for all demo accounts: {password}")
