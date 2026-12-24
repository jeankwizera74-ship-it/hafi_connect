"""Run:  python -m unittest -v"""
import io
import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock
from unittest.mock import patch

from PIL import Image

from app import create_app, db
from app.commands import _user, seed
from app.i18n import RW
from tests.strings import collect

PASSWORD = "test-password-123"
SOON = (date.today() + timedelta(days=10)).isoformat()


def mock_reply(body):
    reply = mock.Mock()
    reply.json.return_value = body
    return reply


class Site(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.app = create_app({"TESTING": True, "SECRET_KEY": "test",
                               "DATABASE": os.path.join(self.folder.name, "t.db"),
                               "COMMISSION_RATE": 0.1, "SMS_PROVIDER": "off", "PAYMENTS": "test"})
        with self.app.app_context():
            seed(PASSWORD)
            _user("admin", "Moderator", "+250788000000", PASSWORD, "Gasabo")

    def tearDown(self):
        self.folder.cleanup()

    # helpers
    def files(self, color="red"):
        def photo(shade):
            out = io.BytesIO()
            Image.new("RGB", (400, 400), shade).save(out, "JPEG")
            out.seek(0)
            return (out, "p.jpg")
        return {"photo1": photo(color), "photo2": photo("blue"), "id_card": photo("green"),
                "cv": (io.BytesIO(b"%PDF-1.4 test"), "cv.pdf"), "id_consent": "yes"}

    def client(self, phone=None):
        client = self.app.test_client()
        if phone:
            response = self.post(client, "/login", identifier=phone, password=PASSWORD)
            self.assertIn("/account", response.request.path)
        return client

    def token(self, client):
        with client.session_transaction() as session:
            session.setdefault("csrf", "tok")
            return session["csrf"]

    def post(self, client, path, /, **data):
        data["csrf_token"] = self.token(client)
        return client.post(path, data=data, follow_redirects=True)

    def row(self, sql, *args):
        with self.app.app_context():
            found = db.one(sql, args)
            return dict(found) if found else None

    def register(self, client, role, phone, **extra):
        data = dict(role=role, full_name="Test Person", phone=phone, district="Huye",
                    password=PASSWORD, confirm=PASSWORD, consent="yes", adult="yes")
        data.update(self.files())
        data.update(extra)
        return self.post(client, "/register", **data)

    # tests
    def test_public_pages_and_search(self):
        client = self.client()
        for url in ("/", "/services/", "/jobs/", "/businesses/", "/register", "/login",
                    "/safety", "/privacy", "/terms", "/pricing", "/healthz", "/services/1",
                    "/jobs/1", "/businesses/1"):
            self.assertEqual(client.get(url).status_code, 200, url)
        self.assertIn(b"Demo Plumber", client.get("/services/?q=pipes&district=Kicukiro").data)
        self.assertNotIn(b"Demo Plumber", client.get("/services/?category=tailor").data)
        self.assertNotIn(b"Demo Plumber", client.get("/services/?q=%25%25").data)
        self.assertIn(b"Shop Assistant", client.get("/search?type=jobs&q=Shop",
                                                    follow_redirects=True).data)
        self.assertEqual(client.get("/nothing").status_code, 404)

    def test_contacts_need_login(self):
        self.assertNotIn(b"+250700000001", self.client().get("/services/1").data)
        self.assertIn(b"+250700000001", self.client("0700000005").get("/services/1").data)

    def test_language(self):
        client = self.client()
        client.get("/lang/rw")
        self.assertIn("Shaka serivisi".encode(), client.get("/").data)
        self.assertEqual(client.get("/lang/xx").status_code, 404)

    def test_every_string_is_translated(self):
        self.assertEqual([s for s in collect() if s not in RW], [])

    def test_security(self):
        client = self.client()
        self.assertEqual(client.post("/login", data={}).status_code, 400)  # no CSRF token
        self.register(self.client(), "customer", "0782222222")
        self.assertIn(b"already has an account", self.register(client, "customer", "0782222222").data)
        self.register(client, "admin", "0788111222")
        self.assertIsNone(self.row("SELECT 1 FROM users WHERE phone='+250788111222'"))
        self.register(client, "customer", "12345")
        self.assertEqual(self.row("SELECT COUNT(*) n FROM users")["n"], 7)
        self.assertEqual(self.client("0700000005").get("/admin/").status_code, 403)
        away = self.post(client, "/login?next=//evil.example", identifier="0700000005",
                         password=PASSWORD)
        self.assertEqual(away.request.path, "/account/")

    def test_login_is_rate_limited(self):
        client = self.client()
        for _ in range(6):
            self.post(client, "/login", identifier="0700000005", password="wrong")
        response = self.post(client, "/login", identifier="0700000005", password=PASSWORD)
        self.assertIn(b"Too many attempts", response.data)

    def test_register_logout(self):
        client = self.client()
        self.assertIn(b"Account created", self.register(client, "customer", "078 123 4567").data)
        self.assertIsNotNone(self.row("SELECT 1 FROM users WHERE phone='+250781234567'"))
        self.post(client, "/logout")
        self.assertIn("/login", client.get("/account/", follow_redirects=True).request.path)

    def test_provider_moderation_booking_and_review(self):
        worker, admin, customer = self.client(), self.client("0788000000"), self.client("0700000005")
        self.register(worker, "worker", "0781111111")
        profile = dict(category="carpenter", skills="Beds and tables", district="Huye",
                       description="I make strong furniture for homes.",
                       contact_phone="0781111111")
        self.post(worker, "/account/provider", contact_consent="yes", **profile)  # not verified yet
        self.assertIsNone(self.row("SELECT 1 FROM providers WHERE category='carpenter'"))
        uid = self.row("SELECT id FROM users WHERE phone='+250781111111'")["id"]
        self.post(admin, f"/admin/identity/{uid}/approve")
        self.post(worker, "/account/provider", **profile)  # no consent: rejected
        self.assertIsNone(self.row("SELECT 1 FROM providers WHERE category='carpenter'"))
        self.post(worker, "/account/provider", contact_consent="yes", **profile)
        pid = self.row("SELECT id FROM providers WHERE category='carpenter'")["id"]
        self.assertEqual(self.client().get(f"/services/{pid}").status_code, 404)
        self.post(admin, f"/admin/provider/{pid}/approve")
        self.assertEqual(self.client().get(f"/services/{pid}").status_code, 200)

        review = dict(rating="5", comment="Very good work")
        self.assertIn(b"403", self.post(customer, f"/services/{pid}/review", **review).data)
        self.post(customer, f"/services/{pid}/book", details="I need a new table please",
                  preferred_date=SOON, share="yes")
        booking = self.row("SELECT id FROM bookings")["id"]
        self.post(worker, f"/account/booking/{booking}/accept")
        self.post(customer, f"/account/booking/{booking}/complete", price="20000")
        self.assertEqual(self.row("SELECT commission_amount c FROM bookings")["c"], 2000)
        self.post(customer, f"/services/{pid}/review", **review)
        self.assertIn(b"Very good work", self.client().get(f"/services/{pid}").data)

    def test_job_posting_application_and_reports(self):
        business, admin = self.client("0700000004"), self.client("0788000000")
        job = dict(title="Cleaner needed", category="cleaner", district="Gasabo",
                   job_type="part_time", deadline=SOON, no_fee="yes",
                   description="Clean the shop daily. Pay a registration fee by MoMo first.")
        self.post(business, "/jobs/new", **job)
        jid = self.row("SELECT id FROM jobs WHERE title='Cleaner needed'")["id"]
        self.assertEqual(self.client().get(f"/jobs/{jid}").status_code, 404)
        self.assertIn(b"Possible scam words", admin.get("/admin/").data)
        self.post(admin, f"/admin/job/{jid}/approve")

        worker = self.client("0700000001")
        self.post(worker, "/account/seeker", headline="Cleaner", skills="Cleaning")
        apply = dict(message="I am careful and on time.", share="yes")
        self.assertIn(b"application was sent", self.post(worker, f"/jobs/{jid}/apply", **apply).data)
        self.assertIn(b"already applied", self.post(worker, f"/jobs/{jid}/apply", **apply).data)
        self.assertIn(b"I am careful", business.get("/account/").data)

        for phone in ("0700000002", "0700000003", "0700000005"):
            self.post(self.client(phone), f"/report/job/{jid}", reason="fraud", back="/")
        self.assertEqual(self.row("SELECT status FROM jobs WHERE id=?", jid)["status"], "pending")
        report = self.row("SELECT id FROM reports")["id"]
        self.post(admin, f"/admin/report/{report}/hide")
        self.assertEqual(self.row("SELECT status FROM jobs WHERE id=?", jid)["status"], "rejected")

    def test_business_enquiry_and_account_deletion(self):
        customer, business = self.client("0700000005"), self.client("0700000004")
        self.post(customer, "/businesses/1/contact", message="Do you sell white paint?", share="yes")
        eid = self.row("SELECT id FROM enquiries")["id"]
        self.post(business, f"/account/enquiry/{eid}/reply", reply="Yes we do.")
        self.assertIn(b"Yes we do.", customer.get("/account/").data)
        self.post(customer, "/businesses/1/review", rating="4", comment="Quick reply")
        self.assertIsNotNone(self.row("SELECT 1 FROM reviews"))
        self.post(business, "/account/delete", current=PASSWORD)
        for table in ("businesses", "jobs", "reviews", "enquiries"):
            self.assertIsNone(self.row(f"SELECT 1 FROM {table}"), table)

    def test_admin_tools(self):
        admin = self.client("0788000000")
        self.post(admin, "/admin/ads", title="Sale", body="Paint offer", url="javascript:alert(1)",
                  ends_on=SOON)
        self.assertIsNone(self.row("SELECT 1 FROM ads"))
        self.post(admin, "/admin/ads", title="Sale", body="Paint offer", url="https://example.com",
                  ends_on=SOON)
        self.assertIn(b"Paint offer", self.client().get("/").data)
        self.post(admin, "/admin/provider/1/feature", days="30")
        self.post(admin, "/admin/business/1/verify")
        self.assertIn(b"Verified", self.client().get("/businesses/1").data)
        customer = self.client("0700000005")
        self.post(admin, "/admin/user", phone="0700000005", action="suspend")
        self.assertIn("/login", customer.get("/account/", follow_redirects=True).request.path)

    def test_password_needs_letters_and_numbers(self):
        for weak in ("onlyletters", "123456789", "ab1"):
            client = self.client()
            self.register(client, "customer", "0785555555", password=weak, confirm=weak)
            self.assertIsNone(self.row("SELECT 1 FROM users WHERE phone='+250785555555'"), weak)

    def test_sms_verification(self):
        self.app.config["SMS_PROVIDER"] = "console"
        client = self.client()
        with patch("app.sms.send", return_value=True) as send:
            page = self.register(client, "customer", "0788222333")
            self.assertEqual(page.request.path, "/account/phone")
        code = send.call_args[0][1].split("code: ")[1][:6]
        wrong = "000000" if code != "000000" else "111111"
        self.assertIn(b"Wrong or expired", self.post(client, "/account/phone", code=wrong).data)
        self.assertIn(b"phone number is verified", self.post(client, "/account/phone", code=code).data)

    def test_payment_features_listing_once(self):
        business = self.client("0700000004")
        self.post(business, "/account/promote/business/1", days="7", phone="0781234567")
        before = self.row("SELECT featured_until f FROM businesses")["f"]
        self.assertEqual(self.row("SELECT status FROM payments")["status"], "pending")
        self.post(business, "/account/payment/1")
        after = self.row("SELECT featured_until f FROM businesses")["f"]
        self.assertEqual((date.fromisoformat(after) - date.fromisoformat(before)).days, 7)
        self.post(business, "/account/payment/1")
        self.assertEqual(self.row("SELECT featured_until f FROM businesses")["f"], after)
        self.assertEqual(self.client("0700000005").get("/account/payment/1").status_code, 404)

    def test_momo_needs_matching_successful_reply(self):
        self.app.config.update(PAYMENTS="momo")
        business = self.client("0700000004")

        def reply(status, amount):
            def fake(method, url, **kwargs):
                body = {"access_token": "t"} if "token" in url else {
                    "status": status, "amount": str(amount), "currency": self.app.config["MOMO_CURRENCY"]}
                return mock_reply(body)
            return patch("app.payments.requests.request", side_effect=fake)

        with reply("PENDING", 2000):
            self.post(business, "/account/promote/business/1", days="7", phone="0781234567")
        for status, amount, expected in (("PENDING", 2000, "pending"), ("SUCCESSFUL", 5, "pending"),
                                         ("SUCCESSFUL", 2000, "successful")):
            with reply(status, amount):
                self.post(business, "/account/payment/1")
            self.assertEqual(self.row("SELECT status FROM payments")["status"], expected)

    def test_photos_notifications_and_admin_login(self):
        worker, admin = self.client("0700000001"), self.client()
        self.assertIn(b"/admin/login", admin.get("/").data)
        refused = self.post(admin, "/admin/login", identifier="0700000005", password=PASSWORD)
        self.assertIn(b"Wrong phone", refused.data)
        page = self.post(admin, "/admin/login", identifier="0788000000", password=PASSWORD)
        self.assertEqual(page.request.path, "/admin/")
        self.post(worker, "/account/photos/provider/1", photo=self.files()["photo1"])
        self.assertEqual(self.client().get("/photo/1").status_code, 404)  # not approved yet
        self.post(admin, "/admin/photo/1/approve")
        self.assertEqual(self.client().get("/photo/1").status_code, 200)
        customer = self.client("0700000005")
        self.post(customer, "/services/1/book", details="Please fix my house wiring",
                  preferred_date=SOON, share="yes")
        self.assertIn(b"new booking request", worker.get("/account/notifications").data)

    def test_identity_documents(self):
        client = self.client()
        self.register(client, "worker", "0783333333", cv="")  # job seekers need a CV
        self.assertIsNone(self.row("SELECT 1 FROM users WHERE phone='+250783333333'"))
        for role, phone in (("customer", "0786666666"), ("business", "0787777777")):
            self.register(self.client(), role, phone, cv="")
            self.assertIsNotNone(self.row("SELECT 1 FROM users WHERE phone=?", "+25" + phone))
        self.assertIsNone(self.row("SELECT 1 FROM documents WHERE kind='cv'"))
        with patch("app.identity.ai_score", return_value=0.97):
            page = self.register(client, "worker", "0783333333")
        self.assertIn(b"looks AI-generated", page.data)
        self.assertIsNone(self.row("SELECT 1 FROM users WHERE phone='+250783333333'"))
        with patch("app.identity.ai_score", return_value=0.02):
            self.register(client, "worker", "0783333333")
        doc = self.row("SELECT id, data FROM documents WHERE kind='cv'")
        self.assertNotIn(b"%PDF", doc["data"])  # encrypted
        url = f"/account/file/{doc['id']}"
        self.assertTrue(client.get(url).data.startswith(b"%PDF"))
        self.assertEqual(self.client("0700000005").get(url).status_code, 404)
        admin = self.client("0788000000")
        self.assertEqual(admin.get(url).status_code, 200)
        self.assertIn(b"AI score 2%", admin.get("/admin/").data)
        self.post(client, "/account/delete", current=PASSWORD)
        self.assertIsNone(self.row("SELECT 1 FROM documents WHERE kind='cv'"))


if __name__ == "__main__":
    unittest.main()
