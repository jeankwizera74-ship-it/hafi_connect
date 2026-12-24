"""SMS sending. Providers: africastalking, console (prints, for local testing), off."""
import requests
from flask import current_app


def enabled():
    return current_app.config["SMS_PROVIDER"] != "off"


def send(phone, message):
    """Return True when the message was handed over. Never raises."""
    config = current_app.config
    if config["SMS_PROVIDER"] == "console":
        print(f"\n*** SMS to {phone}: {message} ***\n", flush=True)
        return True
    if config["SMS_PROVIDER"] != "africastalking":
        return False
    sandbox = config["AT_USERNAME"] == "sandbox"
    host = "api.sandbox.africastalking.com" if sandbox else "api.africastalking.com"
    data = {"username": config["AT_USERNAME"], "message": message, "bulkSMSMode": 1}
    if sandbox:
        url, data["to"] = f"https://{host}/version1/messaging", phone
    else:
        url = f"https://{host}/version1/messaging/bulk"
        data.update(phoneNumber=[phone], senderId=config["AT_SENDER"])
    try:
        reply = requests.post(url, data=data, timeout=15,
                              headers={"apiKey": config["AT_API_KEY"], "Accept": "application/json"})
        reply.raise_for_status()
        recipients = reply.json()["SMSMessageData"]["Recipients"]
        return bool(recipients) and recipients[0]["status"] == "Success"
    except Exception:
        current_app.logger.warning("SMS not sent", exc_info=True)
        return False
