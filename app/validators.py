"""Server-side validation. Browser checks help users; these are the ones we trust."""
import re
from datetime import date, timedelta

from .i18n import t

PHONE_RE = re.compile(r"^(?:\+?250|0)(7[2389]\d{7})$")
# Looser form for finding an existing account (also matches the 070 demo accounts).
ANY_PHONE_RE = re.compile(r"^(?:\+?250|0)(7\d{8})$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


def clean_phone(raw, pattern=PHONE_RE):
    """Return +2507XXXXXXXX for a Rwandan mobile number, or None."""
    match = pattern.match(re.sub(r"[\s\-()]", "", raw or ""))
    return f"+250{match.group(1)}" if match else None


def strong_password(value):
    return 8 <= len(value) <= 128 and bool(re.search(r"[A-Za-z]", value)) and bool(re.search(r"[0-9]", value))


class Form:
    def __init__(self, data):
        self.data = data
        self.errors = []

    def error(self, label, message):
        self.errors.append(f"{t(label)}: {t(message)}")

    def text(self, name, label, required=True, min_len=2, max_len=120):
        value = (self.data.get(name) or "").strip().replace("\x00", "")
        if not value:
            if required:
                self.error(label, "This is required.")
            return ""
        if len(value) < min_len:
            self.error(label, "Too short.")
        if len(value) > max_len:
            self.error(label, "Too long.")
        return value

    def long_text(self, name, label, required=True, min_len=10, max_len=2000):
        return self.text(name, label, required, min_len, max_len)

    def choice(self, name, label, options):
        value = self.data.get(name, "")
        if value not in options:
            self.error(label, "Choose one from the list.")
        return value

    def phone(self, name, label, required=True):
        raw = (self.data.get(name) or "").strip()
        if not raw and not required:
            return None
        number = clean_phone(raw)
        if not number:
            self.error(label, "Enter a Rwandan mobile number, for example 0781234567.")
        return number

    def email(self, name, label):
        value = (self.data.get(name) or "").strip().lower()
        if not value:
            return None
        if len(value) > 120 or not EMAIL_RE.match(value):
            self.error(label, "Enter a valid email address.")
        return value

    def date(self, name, label, max_days=365):
        try:
            value = date.fromisoformat(self.data.get(name, ""))
        except ValueError:
            self.error(label, "Choose a date.")
            return ""
        if not date.today() <= value <= date.today() + timedelta(days=max_days):
            self.error(label, "Choose a date from today onwards, within the allowed period.")
        return value.isoformat()

    def number(self, name, label, low, high):
        raw = (self.data.get(name) or "").strip()
        if not raw.isdecimal() or len(raw) > 12 or not low <= int(raw) <= high:
            self.error(label, "Enter a valid number.")
            return None
        return int(raw)

    def must_accept(self, name, message):
        if self.data.get(name) != "yes":
            self.errors.append(t(message))
            return 0
        return 1
