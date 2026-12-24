# Hafi Connect Rwanda
*Connecting People, Creating Opportunities.*

## Quickest way to test
Install Python, then double-click `START_WINDOWS.bat` (Windows) or run `python start.py`.
Test logins are printed and saved in `instance/LOGINS.txt`.

## Manual setup (Python 3.10 or newer)
    python -m venv venv
    venv\Scripts\activate            # Windows
    source venv/bin/activate         # Linux / macOS
    pip install -r requirements.txt
    flask --app run create-admin     # your moderator account
    flask --app run seed-demo        # optional sample data (local testing only)
    python run.py                    # open http://127.0.0.1:5000
    python -m unittest -v            # tests

`seed-demo` prints the demo logins and a random password.

## How it is organised
    Browser (phone or computer)
        |  HTTPS
    Flask app  app/routes/      pages and actions
               app/templates/   HTML
               app/static/      CSS, JavaScript
               app/security.py, validators.py, listing.py
        |
    SQLite     instance/hafi.db   (tables in app/schema.sql)

## Daily moderation (/admin/)
* Approve or reject new profiles, businesses and jobs. Read any scam-word warning.
* "Verified": press only after you have checked the business (call them, check the TIN).
* Reports: three different users reporting a listing hides it until you decide.
* Feature a listing, add adverts, reset a password (confirm identity first), suspend users.

## Identity check and AI photos
* Every new user uploads two face photos and an ID image (job seekers also a PDF CV). Files are encrypted in the database.
* Users can browse at once, but cannot book, apply, publish, message or review until approved in /admin/.
* Automatic AI detection needs a Sightengine account: set `HAFI_SIGHTENGINE_USER` and
  `HAFI_SIGHTENGINE_SECRET`. Without them, photos are marked NOT CHECKED and you judge them yourself
  (only files that label themselves as AI are refused).
* No detector is perfect. Never rely on the score alone.
* `HAFI_FILE_KEY` (production): `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`
  Keep a safe copy. If it is lost, the uploaded files cannot be opened.
* Sending photos abroad for detection needs NCSA authorisation or another legal ground: check before launch.

## Kinyarwanda
Translations are in `app/rw.tsv` (English, TAB, Kinyarwanda). Have a fluent speaker
review them. The Privacy Notice, Terms and admin panel are English only.

## Going live
Set these environment variables on the server (see `.env.example`; that file is not
loaded automatically):

* `HAFI_ENV=production`
* `HAFI_SECRET_KEY` (make one: `python -c "import secrets;print(secrets.token_hex(32))"`)
* `HAFI_FILE_KEY` (make a second random value the same way)
* `HAFI_SUPPORT_PHONE`
* `HAFI_TRUST_PROXY=1` if the app is behind a proxy

Then run it behind HTTPS:

    waitress-serve --listen=127.0.0.1:8000 run:app

Back up daily with `flask --app run backup` and copy the file off the server.
SQLite needs a permanent disk; do not use hosting that wipes files on restart.

### Before public launch
- [ ] Register with the NCSA Data Protection and Privacy Office as a data controller (Law 058/2021).
- [ ] Host in Rwanda, or get NCSA authorisation to store data abroad (backups too).
- [ ] Ask about business registration with RDB and your tax obligations.
- [ ] Have the Privacy Notice and Terms reviewed and translated.
- [ ] Add a support phone number and decide who moderates each day.
- [ ] Never run `seed-demo` on the live database.

## Known limits of this first version
* SMS codes and Mobile Money have not been tried with real accounts.
* In production, SMS verification is off until Africa's Talking keys are set.
* Notifications are shown on the site; only a few are also sent by SMS.
* Commission is only recorded, from the amount the customer types. It is not collected.
* The 18+ age rule is stated in the Terms only.

## SMS, payments, photos, notifications
* Local testing: SMS codes are printed in the window running the site; payments are in TEST MODE.
* Live SMS and MoMo: fill in the settings in `.env.example`.
* Run `flask --app run check-payments` every few minutes to confirm pending payments.
* Listing photos appear after an admin approves them.
* Admin login link is at the bottom of every page.

## Later: PostgreSQL
Move when SQLite becomes slow or you need more than one server. It means replacing `app/db.py`
and adjusting SQL in `schema.sql` and a few queries.

## Hosting on Render
* A free Render web service does **not** keep files: the SQLite database is erased on every
  redeploy, restart or spin-down. Use a paid instance with a persistent disk (mount `/var/data`)
  and set `HAFI_DATABASE=/var/data/hafi.db`.
* Build command: `pip install -r requirements.txt`
* Start command: `waitress-serve --listen=0.0.0.0:$PORT run:app`
* Required: `HAFI_ENV=production`, `HAFI_SECRET_KEY`, `HAFI_FILE_KEY`, `HAFI_TRUST_PROXY=1`.

## Sector and cell suggestions
Save an official list as `app/data/locations.csv` with the header `district,sector,cell`
(see `locations.example.csv`). Without it, people type the sector and cell.

## Admin security code
Turn it on at /admin/security. If the phone is lost: `flask --app run admin-2fa-off`.
