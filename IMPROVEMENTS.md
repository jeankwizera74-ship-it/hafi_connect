# Hafi Connect: review and improvements

Based on the project source code. The live site could not be opened from the build workspace,
so it was not compared with this code.

## What was missing, what changed, and why

| Gap found | What was added | Why |
|---|---|---|
| No community marketplace | /market for farm produce, goods and local services: price, unit, photo, approval, reports, featuring, "sold" | Lets farmers and technicians reach customers |
| Search by district only | Province, sector, cell and (marketplace) price filters | Find things near a chosen place |
| No saved items | Save jobs, businesses, providers and listings | Come back to them easily |
| One question and one reply only | Private messages with marketplace sellers, unread count, block | Buyers and sellers can talk without publishing numbers |
| No job alerts | Alerts by category and district, one notice per job | Job seekers hear of new work |
| Application stages too few | Added "interview" and "hired" | Track an application to the end |
| No premium accounts | Business premium: more listings and a badge, paid by Mobile Money | Revenue; searching and applying stay free |
| Prices and commission unclear | Prices page and booking form show them | Transparency |
| Admin had one page | User search, statistics, fraud watch, action log, product approval | Run and police the site |
| Admin protected by password only | Optional 6-digit authenticator code, 8-hour admin sessions | Admin accounts can see identity documents |
| No way to get your own data | "Download my data" | Data protection |
| Basic phone design | Quick links, "near you", bottom bar, progress bar, closable notices | Easier on small phones |
| Static files reloaded often | Cached for a week, links change when files change | Less mobile data |

Existing features, addresses and accounts are kept. The database upgrades itself on start;
a test upgrades a database from the previous release and checks that its rows survive.

## Added after the first review

| Gap | Added | Why |
|---|---|---|
| Forgotten password needed an admin | Reset by SMS code (needs SMS keys; not for admins) | People are not locked out |
| Private messages could not be reported | Report button; moderator sees only the reported message | Stop scams and abuse |
| 18+ rule only written in the Terms | Required tick box at registration (self-declared) | Children's data has stricter rules |
| No way to get a backup from a hosted site | Admin download, needs password and security code | Recover from data loss |

## Tested
* Automated tests: `python -m unittest` (old flows, new features, upgrade).
* Browser check at phone and desktop width.

## Not finished or not verified
* **Kinyarwanda** was written by an AI and needs review by a fluent speaker.
* Admin panel, Privacy Notice and Terms are English only.
* SMS, Mobile Money and AI-photo detection were not tried with real accounts.
* Sector and cell lists need an official CSV; matching is on the exact spelling.
* Messages are not sent by SMS or push.
* Business adverts are still added by the admin; there is no self-service payment for them.
* Commission is recorded, not collected.
* PostgreSQL is left until traffic needs it.
* No professional security audit or load test has been done.

## Before real users
* Use hosting that keeps files (see README, "Hosting on Render").
* Generate new secret and file keys if the current ones were ever shared. Do this before anyone
  uploads documents: changing HAFI_FILE_KEY later makes stored files unreadable.
* Register with the NCSA Data Protection and Privacy Office (Law 058/2021). Storing or sending
  personal data outside Rwanda needs its authorisation; this includes foreign hosting.
