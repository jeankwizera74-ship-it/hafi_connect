"""Marketplace, search filters, saved items, messages, alerts, premium, admin tools and upgrades."""
import io
import os
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

from app import create_app, db, totp
from tests import test_app
from tests.test_app import PASSWORD, SOON


class Features(test_app.Site):
    def make_product(self, phone="0700000001", **extra):
        seller = self.client(phone)
        data = dict(kind="agriculture", title="Fresh maize", description="Good dry maize from our farm.",
                    price="500", unit="kg", district="Huye", sector="Tumba", cell="Cyarwa")
        data.update(extra)
        self.post(seller, "/market/new", **data)
        return seller

    def test_marketplace_moderation_and_filters(self):
        picture = io.BytesIO()
        Image.new("RGB", (900, 700), "yellow").save(picture, "JPEG")
        picture.seek(0)
        self.make_product(photo=(picture, "maize.jpg"))
        pid = self.row("SELECT id FROM products")["id"]
        anyone, admin = self.client(), self.client("0788000000")
        self.assertEqual(anyone.get(f"/market/{pid}").status_code, 404)
        self.assertEqual(anyone.get(f"/market/{pid}/photo").status_code, 404)
        self.assertIn(b"Fresh maize", admin.get("/admin/").data)
        self.post(admin, f"/admin/product/{pid}/approve")
        self.assertEqual(anyone.get(f"/market/{pid}/photo").status_code, 200)
        for query in ("", "?q=maize", "?province=Southern+Province", "?district=Huye&sector=tumba&cell=CYARWA",
                      "?category=agriculture&min_price=400&max_price=600"):
            self.assertIn(b"Fresh maize", anyone.get("/market/" + query).data, query)
        for query in ("?province=Kigali+City", "?sector=Other", "?category=service", "?min_price=501",
                      "?max_price=499"):
            self.assertNotIn(b"Fresh maize", anyone.get("/market/" + query).data, query)
        self.assertIn(b"Fresh maize", anyone.get("/").data)
        self.assertIn(b"Fresh maize", anyone.get("/search?type=market&q=maize", follow_redirects=True).data)
        other = self.client("0700000005")
        self.assertEqual(other.get(f"/market/{pid}/edit").status_code, 404)
        self.post(other, f"/market/{pid}/delete")
        self.assertIsNotNone(self.row("SELECT 1 FROM products"))

    def test_saved_messages_block_and_export(self):
        seller = self.make_product()
        self.post(self.client("0788000000"), "/admin/product/1/approve")
        buyer = self.client("0700000005")
        seller_id = self.row("SELECT user_id u FROM products")["u"]
        buyer_id = self.row("SELECT id FROM users WHERE phone='+250700000005'")["id"]
        self.post(buyer, "/account/save/product/1", back="/market/1")
        self.assertIn(b"Fresh maize", buyer.get("/account/saved").data)
        self.post(buyer, f"/account/messages/{seller_id}", body="Is the maize still there?")
        self.assertIn(b"Is the maize", seller.get(f"/account/messages/{buyer_id}").data)
        stranger = self.client("0700000004")
        self.assertNotIn(b"Is the maize", stranger.get("/account/messages").data)
        self.assertEqual(stranger.get(f"/account/messages/{buyer_id}").status_code, 404)
        self.post(seller, f"/account/messages/{buyer_id}", action="block")
        self.assertIn(b"403", self.post(buyer, f"/account/messages/{seller_id}", body="Hello?").data)
        export = buyer.get("/account/export")
        self.assertIn(b"Is the maize", export.data)
        self.assertNotIn(b"password", export.data)

    def test_job_alert_stages_and_cell(self):
        worker, business, admin = (self.client(p) for p in ("0700000001", "0700000004", "0788000000"))
        self.post(worker, "/account/alerts", category="cleaner", district="")
        job = dict(title="Office cleaner", category="cleaner", district="Gasabo", sector="Remera",
                   cell="Rukiri I", job_type="part_time", deadline=SOON, no_fee="yes",
                   description="Clean our small office every weekday morning.")
        self.post(business, "/jobs/new", **job)
        jid = self.row("SELECT id FROM jobs WHERE title='Office cleaner'")["id"]
        self.post(admin, f"/admin/job/{jid}/approve")
        self.post(admin, f"/admin/job/{jid}/approve")
        self.assertEqual(self.row("SELECT COUNT(*) n FROM notifications WHERE message LIKE 'A new job%'")["n"], 1)
        self.assertIn(b"Office cleaner", self.client().get("/jobs/?sector=Remera&cell=Rukiri+I").data)
        self.post(worker, "/account/seeker", headline="Cleaner", skills="Cleaning")
        self.post(worker, f"/jobs/{jid}/apply", message="I am careful and on time.", share="yes")
        for stage in ("interview", "hired"):
            self.post(business, f"/account/application/1/{stage}")
            self.assertEqual(self.row("SELECT status FROM applications")["status"], stage)

    def test_premium_and_listing_limit(self):
        business = self.client("0700000004")
        self.app.config.update(FREE_LISTINGS=1, PREMIUM_LISTINGS=2)
        for _ in range(2):
            self.make_product("0700000004")
        self.assertEqual(self.row("SELECT COUNT(*) n FROM products")["n"], 1)
        self.post(business, "/account/premium", phone="0781234567")
        self.assertIsNone(self.row("SELECT premium_until p FROM users WHERE phone='+250700000004'")["p"])
        self.post(business, "/account/payment/1")
        self.assertIsNotNone(self.row("SELECT premium_until p FROM users WHERE phone='+250700000004'")["p"])
        self.make_product("0700000004")
        self.assertEqual(self.row("SELECT COUNT(*) n FROM products")["n"], 2)
        self.assertIn(b"Premium", self.client().get("/businesses/1").data)

    def test_admin_pages_log_and_security_code(self):
        admin = self.client("0788000000")
        for url in ("/admin/users", "/admin/users?q=Demo", "/admin/stats", "/admin/security"):
            self.assertEqual(admin.get(url).status_code, 200, url)
            self.assertIn(self.client("0700000005").get(url).status_code, (403,), url)
        with admin.session_transaction() as session:
            secret = session["new_secret"]
        self.post(admin, "/admin/security", code=totp.code_at(secret, int(time.time() // 30) - 1))
        self.assertIsNotNone(self.row("SELECT 1 FROM admin_2fa"))
        self.assertIn(b"/admin/security", admin.get("/admin/").data)
        fresh = self.client()
        page = self.post(fresh, "/login", identifier="0788000000", password=PASSWORD)
        self.assertIn(b"Use the Admin login", page.data)
        page = self.post(fresh, "/admin/login", identifier="0788000000", password=PASSWORD)
        self.assertIn(b"Wrong or expired", page.data)
        page = self.post(fresh, "/admin/login", identifier="0788000000", password=PASSWORD,
                         code=totp.code_at(secret, int(time.time() // 30)))
        self.assertEqual(page.request.path, "/admin/")
        self.assertIsNotNone(self.row("SELECT 1 FROM admin_log"))
        with fresh.session_transaction() as session:
            session["at"] -= 9 * 3600
        self.assertEqual(fresh.get("/admin/").status_code, 302)

    def test_upload_limit_and_pages(self):
        seller = self.client("0700000001")
        for url in ("/market/", "/market/new", "/market/mine", "/account/saved", "/account/messages",
                    "/account/alerts", "/pricing", "/account/promote/provider/1", "/services/?province=x&page=2"):
            self.assertEqual(seller.get(url).status_code, 200, url)
        self.assertEqual(self.client("0700000004").get("/account/premium").status_code, 200)


    def test_password_reset_by_sms(self):
        self.app.config["SMS_PROVIDER"] = "console"
        old_session = self.client("0700000005")
        client = self.client()
        with patch("app.sms.send", return_value=True) as send:
            unknown = self.post(client, "/forgot", phone="0781999999")
            admin = self.post(client, "/forgot", phone="0788000000")
            self.assertEqual(send.call_count, 0)
            known = self.post(client, "/forgot", phone="0700000005")
        for page in (unknown, admin, known):
            self.assertIn(b"If that number has an account", page.data)
        code = send.call_args[0][1].split("code: ")[1][:6]
        wrong = "000000" if code != "000000" else "111111"
        new = dict(phone="0700000005", password="brand-new-pass-9")
        self.assertIn(b"Wrong or expired", self.post(client, "/reset", code=wrong, **new).data)
        self.assertIn(b"Password changed", self.post(client, "/reset", code=code, **new).data)
        self.assertIn(b"Wrong or expired", self.post(client, "/reset", code=code, **new).data)  # once only
        self.assertEqual(old_session.get("/account/").status_code, 302)  # other devices signed out
        page = self.post(client, "/login", identifier="0700000005", password="brand-new-pass-9")
        self.assertEqual(page.request.path, "/account/")

    def test_age_and_message_report(self):
        client = self.client()
        self.register(client, "customer", "0784444444", adult="")
        self.assertIsNone(self.row("SELECT 1 FROM users WHERE phone='+250784444444'"))
        self.make_product()
        admin, buyer = self.client("0788000000"), self.client("0700000005")
        self.post(admin, "/admin/product/1/approve")
        seller = self.client("0700000001")
        seller_id = self.row("SELECT user_id u FROM products")["u"]
        self.post(buyer, f"/account/messages/{seller_id}", body="Rude words here")
        self.post(buyer, "/account/messages/report/1", reason="offensive")  # own message
        self.post(self.client("0700000004"), "/account/messages/report/1", reason="offensive")
        self.assertIsNone(self.row("SELECT 1 FROM reports"))
        self.post(seller, "/account/messages/report/1", reason="offensive")
        self.assertIn(b"Rude words here", admin.get("/admin/").data)
        self.post(admin, "/admin/report/1/hide")
        self.assertIn("removed", self.row("SELECT body FROM messages")["body"])

    def test_backup_needs_password_and_code(self):
        admin = self.client("0788000000")
        self.assertNotIn(b"SQLite format", self.post(admin, "/admin/backup", password=PASSWORD, code="000000").data)
        secret = totp.new_secret()
        uid = self.row("SELECT id FROM users WHERE role='admin'")["id"]
        with self.app.app_context():
            db.execute("INSERT INTO admin_2fa (user_id,secret) VALUES (?,?)", (uid, secret))
        step = int(time.time() // 30)
        page = self.post(admin, "/admin/backup", password="wrong", code=totp.code_at(secret, step))
        self.assertNotIn(b"SQLite format", page.data)
        good = self.post(admin, "/admin/backup", password=PASSWORD, code=totp.code_at(secret, step))
        self.assertTrue(good.data.startswith(b"SQLite format 3"))


# Do not run the original tests a second time through inheritance.
for name in [n for n in dir(test_app.Site) if n.startswith("test_")]:
    setattr(Features, name, None)


class Upgrade(unittest.TestCase):
    """A database made by the previous release must keep its data."""

    def test_old_database_is_upgraded_without_loss(self):
        self.upgrade("old_schema.sql")

    def test_previous_release_is_upgraded_without_loss(self):
        self.upgrade("v5_schema.sql")

    def upgrade(self, schema):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "old.db")
            here = os.path.dirname(__file__)
            old = sqlite3.connect(path)
            with open(os.path.join(here, schema), encoding="utf-8") as handle:
                old.executescript(handle.read())
            old.executescript("""
                INSERT INTO users (id,role,full_name,phone,password_hash,consent_at)
                  VALUES (1,'business','Old Owner','+250780000001','x','2026'),
                         (2,'worker','Old Worker','+250780000002','x','2026');
                INSERT INTO businesses (id,user_id,name,category,district,description,services,contact_phone,status)
                  VALUES (1,1,'Old Shop','retail','Huye','d','s','+250780000001','approved');
                INSERT INTO jobs (id,business_id,title,category,district,job_type,description,deadline,status)
                  VALUES (1,1,'Old Job','retail','Huye','full_time','d','2099-01-01','approved');
                INSERT INTO applications (job_id,user_id,message,status) VALUES (1,2,'hello','shortlisted');
                INSERT INTO reports (reporter_id,target_type,target_id,reason) VALUES (2,'job',1,'fake');
            """)
            old.commit()
            old.close()
            settings = {"TESTING": True, "SECRET_KEY": "test", "DATABASE": path, "PAYMENTS": "test"}
            for _ in range(2):  # starting twice must be harmless
                app = create_app(settings)
                with app.app_context():
                    self.assertEqual(tuple(db.one("SELECT status, message FROM applications")),
                                     ("shortlisted", "hello"))
                    self.assertEqual(db.one("SELECT COUNT(*) n FROM reports")["n"], 1)
                    db.execute("UPDATE applications SET status='hired'")
                    db.execute("UPDATE applications SET status='shortlisted'")
                    db.execute("INSERT OR IGNORE INTO reports (reporter_id,target_type,target_id,reason) "
                               "VALUES (1,'message',9,'other')")
                    db.execute("DELETE FROM reports WHERE target_type='message'")
                    self.assertIsNone(db.one("SELECT name FROM sqlite_master WHERE name LIKE '%\\_old' ESCAPE '\\'"))
                    self.assertEqual(db.query("PRAGMA foreign_key_check"), [])
            client = app.test_client()
            self.assertIn(b"Old Job", client.get("/jobs/").data)
            self.assertIn(b"Old Shop", client.get("/businesses/1").data)


if __name__ == "__main__":
    unittest.main()
