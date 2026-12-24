"""In-site notifications. Text is stored in English and translated when shown."""
from . import db, sms


def notify(user_id, message, link="/account/", text_too=False):
    db.save("notifications", {"user_id": user_id, "message": message, "link": link})
    if text_too and sms.enabled():
        user = db.one("SELECT phone FROM users WHERE id=?", (user_id,))
        if user:
            sms.send(user["phone"], f"Hafi Connect: {message}")


def unread(user_id):
    return db.one("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND seen=0", (user_id,))["n"]
