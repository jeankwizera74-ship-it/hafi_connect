"""Collect every user-facing English string, so no translation gets forgotten."""
import pathlib
import re

from app import constants
from app.locations import PROVINCES

ROOT = pathlib.Path(__file__).resolve().parent.parent / "app"
STATUSES = ["pending", "approved", "rejected", "closed", "sent", "shortlisted",
            "interview", "hired", "sold", "requested", "accepted", "declined", "completed", "cancelled"]


def collect():
    found = set(STATUSES)
    found |= {label for label, _ in constants.CATEGORIES.values()}
    found |= set(constants.JOB_TYPES.values()) | set(constants.REPORT_REASONS.values())
    found |= {label for label, _ in constants.MARKET_KINDS.values()} | set(PROVINCES)
    patterns = [
        r"""\bt\(\s*(['"])((?:(?!\1).)+)\1""",
        r"""form\.(?:text|long_text|choice|phone|email|date|number)\(\s*['"]\w+['"],\s*(['"])((?:(?!\1).)+)\1""",
        r"""\.error\(\w+, (['"])((?:(?!\1).)+)\1""",
        r"""must_accept\((?:['"]\w+['"], )?(['"])((?:(?!\1).)+)\1""",
        r"""m\.(?:field|select)\(['"]\w+['"], (['"])((?:(?!\1).)+)\1""",
        r"""hint=(['"])((?:(?!\1).)+)\1""",
    ]
    for path in [*ROOT.rglob("*.py"), *ROOT.rglob("*.html")]:
        if "admin" in str(path):
            continue  # the moderator panel is English only in the MVP
        source = path.read_text(encoding="utf-8")
        for pattern in patterns:
            found |= {m.group(2) for m in re.finditer(pattern, source)}
    # strings passed to t() through loops and macros
    extra = ["Choose one", "Form", "Customer", "I need services.", "Service provider / job seeker",
             "I offer a skill or I want a job.", "Business owner", "I have a business.", "Accept",
             "Decline", "Shortlist", "You can write a review after a completed booking.",
             "You can write a review after you send this business a message.",
             "Photo 1 (your face)", "Photo 2 (your face, another picture)",
             "National ID or passport (photo)", "CV (PDF), for job seekers",
             "This photo looks AI-generated. Please add a real photo taken with a camera.",
             "The two photos must be different pictures.",
             "You have a new private message.", "Your password was changed.", "A new job matches your alert.",
             "Payment received. Your premium account is active.", "Invite to interview", "Hire",
             "Mark as sold", "Delete", "Find Services", "Jobs", "Businesses", "Marketplace",
             "Security code (only if you turned it on)"]
    extra += [line for line in """You have a new booking request.|You have a new message from a customer.|You have a new job application.|Your booking was accepted.|Your booking was declined.|A booking was cancelled.|A booking was marked completed.|Your job application was updated.|A business replied to your message.|Your listing was approved.|Your listing was not approved.|Your identity was approved.|Your identity was not approved. Please send your documents again.|successful|failed""".split("|")]
    return sorted(found | set(extra) - {"Form"})
