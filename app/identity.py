"""Identity checks: two photos, an ID and a CV, stored encrypted in the database.

AI-photo detection: no method is perfect. With Sightengine keys set, both photos are
scored by their detector. Without keys, only labels left inside a file are caught,
and the moderator must judge the photos.
"""
import base64
import hashlib
import io
import warnings

import requests
from cryptography.fernet import Fernet
from flask import current_app
from PIL import Image, ImageOps

from . import db
from .i18n import t

MAX_PHOTO = 5 * 1024 * 1024
MAX_CV = 3 * 1024 * 1024
PHOTOS = ("photo1", "photo2", "id_card")
AI_LABELS = [b"trainedalgorithmicmedia", b"midjourney", b"stable diffusion", b"dall-e"]
AI_MESSAGE = "This photo looks AI-generated. Please add a real photo taken with a camera."


def _fernet():
    secret = current_app.config["FILE_KEY"]
    key = hashlib.sha256(secret if isinstance(secret, bytes) else secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _read(upload, limit):
    data = upload.read(limit + 1) if upload and upload.filename else b""
    return data if 0 < len(data) <= limit else None


def _clean_photo(data):
    """Return (JPEG without hidden data, labelled_as_ai), or None if not a usable photo."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            if (image.format not in ("JPEG", "PNG", "WEBP") or min(image.size) < 300
                    or image.width * image.height > 50_000_000):
                return None
            lowered = data.lower()
            flagged = any(label in lowered for label in AI_LABELS) or bool(
                {"parameters", "prompt", "workflow"} & set(image.info))
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((1600, 1600))
            out = io.BytesIO()
            image.save(out, "JPEG", quality=88)
    except Exception:  # damaged or hostile files are simply refused
        return None
    return out.getvalue(), flagged


def read_photo(upload):
    """(clean JPEG, labelled_as_ai) or None."""
    data = _read(upload, MAX_PHOTO)
    return _clean_photo(data) if data else None


def read_uploads(files, form, need_cv):
    """Check file types and sizes. Problems are added to form.errors."""
    found = {}
    for kind in PHOTOS:
        data = _read(files.get(kind), MAX_PHOTO)
        cleaned = data and _clean_photo(data)
        if cleaned:
            found[kind] = ("image/jpeg", cleaned[0], cleaned[1])
        else:
            form.errors.append(t("Add two clear photos and your ID photo (JPG or PNG, up to 5 MB each)."))
            break
    if need_cv:  # CVs from anyone else are not even stored
        cv = _read(files.get("cv"), MAX_CV)
        if cv and cv.startswith(b"%PDF-"):
            found["cv"] = ("application/pdf", cv, False)
        else:
            form.errors.append(t("Add your CV as a PDF file (up to 3 MB)."))
    if ("photo1" in found and "photo2" in found and found["photo1"][1] == found["photo2"][1]):
        form.errors.append(t("The two photos must be different pictures."))
    return found


def ai_score(jpeg):
    """0 to 1 (higher = more likely AI), or None if the detector is off or unreachable."""
    user = current_app.config["SIGHTENGINE_USER"]
    secret = current_app.config["SIGHTENGINE_SECRET"]
    if not (user and secret):
        return None
    try:
        reply = requests.post(
            "https://api.sightengine.com/1.0/check.json",
            data={"models": "genai", "api_user": user, "api_secret": secret},
            files={"media": ("photo.jpg", jpeg, "image/jpeg")}, timeout=15).json()
        if reply.get("status") != "success":
            raise ValueError(reply.get("error"))
        return float(reply["type"]["ai_generated"])
    except Exception:
        current_app.logger.warning("AI photo check failed", exc_info=True)
        return None


def check_photos(found, form):
    """Refuse photos that look AI-made. Returns the note shown to the moderator."""
    notes = []
    for kind, label in (("photo1", "Photo 1"), ("photo2", "Photo 2")):
        _, data, flagged = found[kind]
        score = None if flagged else ai_score(data)
        if flagged or (score is not None and score >= current_app.config["AI_LIMIT"]):
            form.errors.append(t(AI_MESSAGE))
            return ""
        notes.append(f"{label}: NOT CHECKED by an AI detector, inspect carefully" if score is None
                     else f"{label}: AI score {score:.0%}")
    return "; ".join(notes)


def save_documents(user_id, found, notes):
    for kind, (mime, data, _) in found.items():
        db.execute("INSERT OR REPLACE INTO documents (user_id,kind,mime,data) VALUES (?,?,?,?)",
                   (user_id, kind, mime, _fernet().encrypt(data)))
    db.execute("INSERT OR REPLACE INTO verifications (user_id,status,ai_notes) VALUES (?,'pending',?)",
               (user_id, notes))


def read_document(row):
    return _fernet().decrypt(row["data"])


def verification(user_id):
    return db.one("SELECT * FROM verifications WHERE user_id=?", (user_id,))
