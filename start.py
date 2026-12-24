"""ONE-STEP START for testing on your own device:  run this file.
Installs Flask if needed, adds sample data, then opens the website."""
import os
import secrets
import subprocess
import sys
import threading
import webbrowser

FOLDER = os.path.dirname(os.path.abspath(__file__))
os.chdir(FOLDER)
sys.path.insert(0, FOLDER)

try:
    import cryptography  # noqa: F401
    import flask  # noqa: F401
    import PIL  # noqa: F401
except ImportError:
    print("Installing requirements (needs internet, first time only)...")
    if subprocess.call([sys.executable, "-m", "pip", "install", "flask", "pillow", "cryptography"]) != 0:
        input("Could not install the requirements. Check your internet, then press Enter to close.")
        sys.exit(1)

# A separate test database, so sample accounts never reach a live site.
os.environ["HAFI_DATABASE"] = os.path.join(FOLDER, "instance", "local_test_v4.db")
os.environ.pop("HAFI_ENV", None)

from app import create_app, db  # noqa: E402
from app.commands import _user, seed  # noqa: E402

app = create_app()
LOGINS = os.path.join(FOLDER, "instance", "LOGINS.txt")
ADDRESS = "http://127.0.0.1:5000"

with app.app_context():
    if not db.one("SELECT 1 FROM users"):
        password = "Hc" + secrets.token_hex(5) + "7"
        seed(password)
        _user("admin", "Test Admin", "+250700000009", password, "Gasabo")
        with open(LOGINS, "w", encoding="utf-8") as handle:
            handle.write(f"Password for all test accounts: {password}\n"
                         "Admin     0700000009\n"
                         "Customer  0700000005\n"
                         "Worker    0700000001\n"
                         "Business  0700000004\n")

if __name__ == "__main__":
    print("\n" + "=" * 46)
    if os.path.exists(LOGINS):
        with open(LOGINS, encoding="utf-8") as handle:
            print(handle.read())
    print(f"Open in your browser:  {ADDRESS}")
    print("Keep this window open. Press Ctrl+C to stop.")
    print("=" * 46 + "\n")
    threading.Timer(1.5, webbrowser.open, [ADDRESS]).start()
    app.run(host="127.0.0.1", port=5000, debug=False)
