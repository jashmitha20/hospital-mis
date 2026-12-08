# Hospital Management Information System (Hospital MIS)

A full-stack web application: **frontend** (HTML/CSS/JavaScript) + **backend** (Python REST API) + **database** (SQLite).
Needs only **Python 3.8+**. No `pip install`, no internet, no extra software.

## How to run
```
cd hospital-mis
python server.py          (on Windows you can also use:  py server.py)
```
Open **http://localhost:8000** in your browser. The database file `hospital.db` is created automatically on first run.
To stop the server press `Ctrl + C`. To start fresh, stop the server and delete `hospital.db`.

## Pages
Each module is its own page with its own address, for example `http://localhost:8000/patients`, `/appointments`, `/beds`, `/pharmacy`, `/billing`, `/reports`, `/audit` and `/mypatients` (doctors). The menu bar uses normal links. A user who opens a page their role cannot use is sent to their own first page, and a user who is not signed in is sent to the sign-in page.

## Demo accounts
| Username | Password | Role |
|---|---|---|
| manager | Manager@123 | Manager |
| reception | Reception@123 | Receptionist |
| nurse | Nurse@1234 | Nurse |
| pharmacist | Pharmacist@123 | Pharmacist |
| accounts | Accounts@123 | Accountant |
| drmehta | DrMehta@123 | Dr. Mehta (General Medicine) |
| drrao | DrRao@12345 | Dr. Rao (Cardiology) |
| driyer | DrIyer@1234 | Dr. Iyer (Orthopedics) |

Tip: log in as **manager**, open *Reports* and press **Load sample data** to fill the dashboard charts.

## Architecture (3 tiers)
```
Browser (separate pages: /patients, /beds, /billing ... + shared app.js + style.css)
      |  JSON over HTTP (fetch, session cookie)
Python backend (server.py)  - REST API, authentication, role checks, business rules
      |  SQL (parameterised)
SQLite database (hospital.db)  - 13 tables with constraints
```
All business rules are enforced **on the server** (the browser only displays data), so they cannot be bypassed from the browser.

## Files
| File | Purpose |
|---|---|
| `server.py` | Backend: HTTP server, REST API, login/sessions, rules, reports, audit log, database setup |
| `static/index.html` | Sign-in page (redirects to your first module after login) |
| `static/<module>.html` | One page per module: `patients`, `appointments`, `beds`, `pharmacy`, `billing`, `reports`, `audit`, `mypatients` |
| `static/app.js`, `static/style.css` | Shared script and styles used by every page |
| `schema.sql` | Database schema (also created automatically) |
| `test_api.py` | 49 automated backend tests: `python test_api.py` |
| `hospital.db` | Database file (created on first run) |

## Database tables
users, sessions, patients, appointments, medicines, prescriptions, prescription_items, beds, charges, bills, bill_items, audit_log.
Constraints used: primary keys, foreign keys, CHECK (age 0-120, stock >= 0, status values), UNIQUE (no duplicate patient, no double-booked doctor slot).

## REST API
| Method & URL | Who | Purpose |
|---|---|---|
| POST /api/login, /api/logout, GET /api/me | all | Sign in / out, current user |
| POST /api/password | signed-in | Change password |
| GET /api/state | signed-in | Data allowed for the user's role |
| POST /api/patients | Receptionist, Manager | Register patient |
| POST /api/appointments, /api/appointments/{id}/cancel | Receptionist, Manager | Book / cancel |
| POST /api/check-medicine, /api/appointments/{id}/consult | Doctor | Allergy check, finish consultation + prescription |
| POST /api/prescriptions/{id}/dispense | Pharmacist, Manager | Dispense (stock check, charges) |
| POST /api/medicines, /api/medicines/{id}/restock, DELETE /api/medicines/{id} | Pharmacist, Manager | Stock management |
| POST /api/beds/{id}/admit, /api/beds/{id}/discharge | Nurse, Manager | Bed management (night-based charge) |
| POST /api/bills, /api/bills/{id}/pay | Accountant, Manager | Generate bill, record payment |
| GET /api/reports | Manager, Accountant | Dashboard data and alerts |
| GET /api/audit | Manager | Tamper-evident audit log |

## Security features
- Passwords stored as **salted PBKDF2-HMAC-SHA256** hashes (200,000 rounds), never as plain text.
- Server-side **sessions** (random token in an HttpOnly, SameSite=Strict cookie); **5-minute idle timeout** enforced by the server.
- **Lockout** after 3 wrong passwords (30 seconds).
- **Role-based authorization on every API call** (HTTP 403 if not allowed).
- **SQL injection protection**: all queries are parameterised, and inputs are validated.
- **CSRF protection**: SameSite cookie + required custom header on all changing requests.
- Security headers: Content-Security-Policy, X-Frame-Options, X-Content-Type-Options.
- **Audit log** with SHA-256 hash chain; tampering is detected and shown in the *Audit log* tab.

## Business rules (enforced by the backend)
Valid name / age / 10-digit mobile (starts 6-9), no duplicate patients; appointment window = today to +2 months, no past slot, no double booking;
consultation only on the appointment day with mandatory notes; automatic **allergy check** before prescribing; dispensing only against a prescription
with stock check; bed charge = nights x ward rate (General 800, ICU 4000, Emergency 1500); bill only after discharge; payment recorded once.

## Run the tests
```
python test_api.py
```
