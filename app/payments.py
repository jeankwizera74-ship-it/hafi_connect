"""Featured-listing payments. Modes: momo (MTN Mobile Money), test (no money), off.

A listing is featured only after OUR server has asked MTN and received SUCCESSFUL.
"""
import uuid
from datetime import date, timedelta

import requests
from flask import current_app

from . import db
from .listing import TABLES
from .notify import notify


def _call(method, path, token=None, **kwargs):
    config = current_app.config
    headers = {"Ocp-Apim-Subscription-Key": config["MOMO_SUBSCRIPTION_KEY"],
               **kwargs.pop("headers", {})}
    if token:
        headers.update({"Authorization": f"Bearer {token}",
                        "X-Target-Environment": config["MOMO_ENVIRONMENT"]})
    reply = requests.request(method, config["MOMO_BASE_URL"] + path, headers=headers,
                             timeout=20, **kwargs)
    reply.raise_for_status()
    return reply


def _token():
    config = current_app.config
    return _call("POST", "/collection/token/",
                 auth=(config["MOMO_API_USER"], config["MOMO_API_KEY"])).json()["access_token"]


def start(user_id, kind, target_id, days, phone, amount=None):
    """Ask the payer to approve on their phone. Returns the payment id."""
    config = current_app.config
    payment = {"user_id": user_id, "reference": str(uuid.uuid4()), "kind": kind,
               "target_id": target_id, "days": days, "amount": amount if amount is not None else config["PRICES"][days],
               "currency": config["MOMO_CURRENCY"], "phone": phone}
    payment_id = db.save("payments", payment)  # saved first, so nothing is ever lost
    if config["PAYMENTS"] == "momo":
        try:
            _call("POST", "/collection/v1_0/requesttopay", _token(),
                  headers={"X-Reference-Id": payment["reference"]},
                  json={"amount": str(payment["amount"]), "currency": payment["currency"],
                        "externalId": str(payment_id),
                        "payer": {"partyIdType": "MSISDN", "partyId": phone.lstrip("+")},
                        "payerMessage": "Hafi Connect", "payeeNote": "Hafi Connect"})
        except Exception:
            # The request may still have reached MTN: leave it pending so it can be checked.
            current_app.logger.warning("MoMo request failed", exc_info=True)
    return payment_id


def refresh(payment):
    """Ask for the latest status and activate the listing once. Returns the status."""
    if payment["status"] != "pending":
        return payment["status"]
    if current_app.config["PAYMENTS"] == "test" and not current_app.config["PRODUCTION"]:
        result = {"status": "SUCCESSFUL", "amount": payment["amount"], "currency": payment["currency"]}
    elif current_app.config["PAYMENTS"] == "momo":
        try:
            result = _call("GET", f"/collection/v1_0/requesttopay/{payment['reference']}",
                           _token()).json()
        except Exception:
            current_app.logger.warning("MoMo status check failed", exc_info=True)
            return "pending"
    else:
        return "pending"
    if result.get("status") == "FAILED":
        db.execute("UPDATE payments SET status='failed' WHERE id=? AND status='pending'", (payment["id"],))
        return "failed"
    if (result.get("status") != "SUCCESSFUL" or result.get("currency") != payment["currency"]
            or float(result.get("amount", 0)) != payment["amount"]):
        return "pending"
    changed = db.execute("UPDATE payments SET status='successful' WHERE id=? AND status='pending'",
                         (payment["id"],)).rowcount
    if changed:  # runs once, however many times "check" is pressed
        if payment["kind"] == "premium":
            _extend("users", "premium_until", payment["target_id"], payment["days"])
            notify(payment["user_id"], "Payment received. Your premium account is active.")
        else:
            _extend(TABLES[payment["kind"]], "featured_until", payment["target_id"], payment["days"])
            notify(payment["user_id"], "Payment received. Your listing is now featured.")
    return "successful"


def _extend(table, column, row_id, days):
    """Add days after the current end date (or from today if it has passed)."""
    row = db.one(f"SELECT {column} until FROM {table} WHERE id=?", (row_id,))
    if row:
        begin = max(date.today(), date.fromisoformat(row["until"] or date.today().isoformat()))
        db.save(table, {column: (begin + timedelta(days=days)).isoformat()}, "id", row_id)
