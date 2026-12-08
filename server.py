#!/usr/bin/env python3
"""
Hospital Management Information System (Hospital MIS) - backend
Python standard library only: http.server + sqlite3 (no pip install needed).

Run:   python server.py        then open  http://localhost:8000
"""
import sqlite3, json, os, re, secrets, hashlib, hmac, time, threading, datetime as dt, sys
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("MIS_DB", os.path.join(BASE, "hospital.db"))
STATIC = os.path.join(BASE, "static")
PORT = int(os.environ.get("PORT", "8000"))
IDLE_SECONDS = int(os.environ.get("MIS_IDLE", "300"))   # server-side session idle timeout
MAX_TRIES, LOCK_SECONDS = 3, int(os.environ.get("MIS_LOCK", "30"))
PBKDF2_ROUNDS = 200_000
WRITE_LOCK = threading.Lock()

DOCTORS = {"Dr. Mehta": ("General Medicine", 300, ["Paracetamol", "Amoxicillin", "Cetirizine", "Insulin"]),
           "Dr. Rao": ("Cardiology", 500, ["Aspirin 75 mg", "Atorvastatin", "Paracetamol"]),
           "Dr. Iyer": ("Orthopedics", 400, ["Diclofenac", "Calcium tablets", "Paracetamol"])}
RATE = {"General": 800, "ICU": 4000, "Emergency": 1500}
SLOTS = ["09:00", "10:00", "11:00", "12:00", "14:00", "15:00", "16:00"]
MODES = ["Cash", "UPI", "Card", "Insurance"]
MODULES = {"Manager": ["reports", "patients", "appointments", "beds", "pharmacy", "billing", "audit"],
           "Receptionist": ["patients", "appointments"], "Nurse": ["beds"], "Pharmacist": ["pharmacy"],
           "Accountant": ["billing", "reports"],
           "Dr. Mehta": ["mypatients"], "Dr. Rao": ["mypatients"], "Dr. Iyer": ["mypatients"]}
DEFAULT_USERS = [("manager", "Manager@123", "Manager", "Hospital Manager"),
                 ("reception", "Reception@123", "Receptionist", "Receptionist"),
                 ("nurse", "Nurse@1234", "Nurse", "Nurse"),
                 ("pharmacist", "Pharmacist@123", "Pharmacist", "Pharmacist"),
                 ("accounts", "Accounts@123", "Accountant", "Accountant"),
                 ("drmehta", "DrMehta@123", "Dr. Mehta", "Dr. Mehta"),
                 ("drrao", "DrRao@12345", "Dr. Rao", "Dr. Rao"),
                 ("driyer", "DrIyer@1234", "Dr. Iyer", "Dr. Iyer")]
MEDS = [("Paracetamol", 120, 2, 30), ("Amoxicillin", 60, 12, 20), ("Insulin", 25, 150, 10), ("Cetirizine", 80, 3, 20),
        ("IV Saline", 40, 45, 15), ("Aspirin 75 mg", 100, 2, 25), ("Atorvastatin", 50, 8, 15),
        ("Diclofenac", 70, 4, 20), ("Calcium tablets", 90, 5, 20)]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  role TEXT NOT NULL, salt TEXT NOT NULL, hash TEXT NOT NULL, failed INTEGER NOT NULL DEFAULT 0,
  locked_until REAL NOT NULL DEFAULT 0, last_login TEXT);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created REAL NOT NULL, last_seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS patients(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  age INTEGER NOT NULL CHECK(age BETWEEN 0 AND 120), gender TEXT NOT NULL CHECK(gender IN ('Male','Female','Other')),
  phone TEXT NOT NULL, allergy TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, UNIQUE(name COLLATE NOCASE, phone));
CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL REFERENCES patients(id),
  doctor TEXT NOT NULL, date TEXT NOT NULL, time TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Booked' CHECK(status IN ('Booked','Completed','Cancelled')), notes TEXT NOT NULL DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS uq_doctor_slot ON appointments(doctor,date,time) WHERE status='Booked';
CREATE UNIQUE INDEX IF NOT EXISTS uq_patient_slot ON appointments(patient_id,date,time) WHERE status='Booked';
CREATE TABLE IF NOT EXISTS medicines(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL COLLATE NOCASE,
  stock INTEGER NOT NULL CHECK(stock>=0), price REAL NOT NULL CHECK(price>0), reorder INTEGER NOT NULL CHECK(reorder>=0));
CREATE TABLE IF NOT EXISTS prescriptions(id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL REFERENCES patients(id),
  doctor TEXT NOT NULL, date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Pending' CHECK(status IN ('Pending','Dispensed')),
  appointment_id INTEGER REFERENCES appointments(id));
CREATE TABLE IF NOT EXISTS prescription_items(id INTEGER PRIMARY KEY AUTOINCREMENT,
  prescription_id INTEGER NOT NULL REFERENCES prescriptions(id) ON DELETE CASCADE,
  medicine_id INTEGER NOT NULL REFERENCES medicines(id), qty INTEGER NOT NULL CHECK(qty>0), dosage TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS beds(id TEXT PRIMARY KEY, ward TEXT NOT NULL CHECK(ward IN ('General','ICU','Emergency')),
  patient_id INTEGER REFERENCES patients(id), admitted TEXT, expected_days INTEGER);
CREATE TABLE IF NOT EXISTS charges(id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL REFERENCES patients(id),
  category TEXT NOT NULL CHECK(category IN ('Consultation','Medicine','Bed')), description TEXT NOT NULL,
  amount REAL NOT NULL CHECK(amount>=0), created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bills(id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL REFERENCES patients(id),
  date TEXT NOT NULL, total REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Unpaid' CHECK(status IN ('Unpaid','Paid')),
  mode TEXT, paid_date TEXT);
CREATE TABLE IF NOT EXISTS bill_items(id INTEGER PRIMARY KEY AUTOINCREMENT, bill_id INTEGER NOT NULL REFERENCES bills(id) ON DELETE CASCADE,
  category TEXT NOT NULL, description TEXT NOT NULL, amount REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, username TEXT NOT NULL,
  role TEXT NOT NULL, action TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
"""

class ApiError(Exception):
    def __init__(self, status, msg): self.status, self.msg = status, msg

def fail(msg, status=400): raise ApiError(status, msg)
def today(): return dt.date.today()
def iso(d): return d.isoformat()
def inr(v): return "\u20b9{:,.0f}".format(v) if abs(v - round(v)) < 1e-9 else "\u20b9{:,.2f}".format(v)

def connect():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

def hash_pw(pw, salt): return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), PBKDF2_ROUNDS).hex()

def init_db():
    c = connect(); c.executescript(SCHEMA)
    if c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        for u, p, r, n in DEFAULT_USERS:
            s = secrets.token_hex(16)
            c.execute("INSERT INTO users(username,name,role,salt,hash) VALUES(?,?,?,?,?)", (u, n, r, s, hash_pw(p, s)))
    seed_base(c); c.commit(); c.close()

def seed_base(c):
    if c.execute("SELECT COUNT(*) FROM medicines").fetchone()[0] == 0:
        c.executemany("INSERT INTO medicines(name,stock,price,reorder) VALUES(?,?,?,?)", MEDS)
    if c.execute("SELECT COUNT(*) FROM beds").fetchone()[0] == 0:
        for w, p, n in (("General", "G", 6), ("ICU", "I", 3), ("Emergency", "E", 3)):
            for i in range(1, n + 1): c.execute("INSERT INTO beds(id,ward) VALUES(?,?)", (f"{p}{i}", w))
    if c.execute("SELECT COUNT(*) FROM patients").fetchone()[0] == 0:
        c.execute("INSERT INTO patients(name,age,gender,phone,allergy,created) VALUES('Ananya Sharma',24,'Female','9876543210','',?)", (iso(today()),))
        c.execute("INSERT INTO patients(name,age,gender,phone,allergy,created) VALUES('Aryan Verma',52,'Male','9123456780','Amoxicillin',?)", (iso(today()),))

# ---------------------------------------------------------------- audit trail (hash chained)
def audit(c, username, role, action):
    row = c.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev = row["hash"] if row else "GENESIS"
    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    h = hashlib.sha256(f"{prev}|{ts}|{username}|{role}|{action}".encode()).hexdigest()
    c.execute("INSERT INTO audit_log(ts,username,role,action,prev_hash,hash) VALUES(?,?,?,?,?,?)", (ts, username, role, action[:200], prev, h))

def verify_audit(c):
    prev = "GENESIS"
    for r in c.execute("SELECT * FROM audit_log ORDER BY id"):
        if r["prev_hash"] != prev or r["hash"] != hashlib.sha256(f"{prev}|{r['ts']}|{r['username']}|{r['role']}|{r['action']}".encode()).hexdigest():
            return False
        prev = r["hash"]
    return True

# ---------------------------------------------------------------- authentication
def login(c, b):
    uname = str(b.get("username", "")).strip().lower(); pw = str(b.get("password", ""))
    if not uname or not pw: fail("Enter username and password.")
    u = c.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
    now = time.time()
    if u and u["locked_until"] > now:
        fail(f"Account locked. Try again in {int(u['locked_until'] - now) + 1} seconds.", 429)
    ok = bool(u) and hmac.compare_digest(hash_pw(pw, u["salt"]), u["hash"])
    if not ok:
        if u:
            f = u["failed"] + 1
            if f >= MAX_TRIES:
                c.execute("UPDATE users SET failed=0, locked_until=? WHERE id=?", (now + LOCK_SECONDS, u["id"]))
                audit(c, uname, "-", f"Account locked after {MAX_TRIES} failed attempts"); c.commit()
                fail("Too many failed attempts. Account locked for 30 seconds.", 429)
            c.execute("UPDATE users SET failed=? WHERE id=?", (f, u["id"]))
            audit(c, uname, "-", "Failed login"); c.commit()
            fail(f"Invalid username or password. {MAX_TRIES - f} attempt(s) left.", 401)
        hash_pw(pw, "00" * 16)  # keep timing similar for unknown usernames
        fail("Invalid username or password.", 401)
    token = secrets.token_urlsafe(32)
    c.execute("UPDATE users SET failed=0, locked_until=0, last_login=? WHERE id=?", (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), u["id"]))
    c.execute("INSERT INTO sessions(token_hash,user_id,created,last_seen) VALUES(?,?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), u["id"], now, now))
    audit(c, u["name"], u["role"], "Signed in"); c.commit()
    return token, {"username": u["username"], "name": u["name"], "role": u["role"], "modules": MODULES[u["role"]]}

def session_user(c, token):
    if not token: return None
    th = hashlib.sha256(token.encode()).hexdigest()
    r = c.execute("SELECT s.last_seen, u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?", (th,)).fetchone()
    if not r: return None
    now = time.time()
    if now - r["last_seen"] > IDLE_SECONDS:
        c.execute("DELETE FROM sessions WHERE token_hash=?", (th,)); audit(c, r["name"], r["role"], "Session expired (idle timeout)"); c.commit(); return None
    c.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now, th)); c.commit()
    return dict(r)

def change_password(c, u, b):
    cur, new, conf = str(b.get("current", "")), str(b.get("new", "")), str(b.get("confirm", ""))
    if not hmac.compare_digest(hash_pw(cur, u["salt"]), u["hash"]): fail("Current password is wrong.")
    if len(new) < 8 or not re.search("[a-z]", new) or not re.search("[A-Z]", new) or not re.search(r"\d", new):
        fail("New password must have 8+ characters, upper-case, lower-case and a digit.")
    if new != conf: fail("New passwords do not match.")
    if new == cur: fail("New password must be different.")
    s = secrets.token_hex(16)
    c.execute("UPDATE users SET salt=?, hash=? WHERE id=?", (s, hash_pw(new, s), u["id"]))
    audit(c, u["name"], u["role"], "Password changed"); return {"message": "Password changed successfully."}

# ---------------------------------------------------------------- helpers
def pid_ok(c, pid):
    try: pid = int(pid)
    except Exception: fail("Choose a patient.")
    p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
    if not p: fail("Patient not found.", 404)
    return p

def valid_date(s, what="date"):
    try: return dt.date.fromisoformat(str(s))
    except Exception: fail(f"Enter a valid {what}.")

def add_months(d, n):
    m = d.month - 1 + n; y = d.year + m // 12; m = m % 12 + 1
    import calendar
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))

def allergy_hit(p, med_name):
    for w in (p["allergy"] or "").lower().split(","):
        w = w.strip()
        if len(w) > 2 and w in med_name.lower(): return w
    return None

# ---------------------------------------------------------------- actions
def add_patient(c, u, b):
    name = str(b.get("name", "")).strip(); phone = str(b.get("phone", "")).strip(); allergy = str(b.get("allergy", "")).strip()[:100]
    if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,}", name): fail("Enter a valid full name (letters only).")
    try: age = int(b.get("age"))
    except Exception: fail("Enter a valid age between 0 and 120.")
    if not 0 <= age <= 120: fail("Enter a valid age between 0 and 120.")
    gender = b.get("gender")
    if gender not in ("Male", "Female", "Other"): fail("Select the gender.")
    if not re.fullmatch(r"[6-9]\d{9}", phone) or re.fullmatch(r"(\d)\1{9}", phone):
        fail("Invalid mobile number. It must have 10 digits and start with 6, 7, 8 or 9. Patient not registered.")
    d = c.execute("SELECT id FROM patients WHERE lower(name)=lower(?) AND phone=?", (name, phone)).fetchone()
    if d: fail(f"This patient is already registered as P{d['id']}.")
    cur = c.execute("INSERT INTO patients(name,age,gender,phone,allergy,created) VALUES(?,?,?,?,?,?)", (name, age, gender, phone, allergy, iso(today())))
    audit(c, u["name"], u["role"], f"Registered patient P{cur.lastrowid}"); return {"message": f"Patient registered as P{cur.lastrowid}.", "id": cur.lastrowid}

def book(c, u, b):
    p = pid_ok(c, b.get("patient_id")); doc = b.get("doctor"); t = b.get("time"); d = valid_date(b.get("date"))
    if doc not in DOCTORS: fail("Choose a doctor.")
    if t not in SLOTS: fail("Choose a time slot.")
    if d < today() or d > add_months(today(), 2): fail(f"Appointments can only be booked from today up to {iso(add_months(today(), 2))}.")
    if d == today() and t <= dt.datetime.now().strftime("%H:%M"): fail(f"The {t} slot has already passed today. Choose a later slot.")
    if c.execute("SELECT 1 FROM appointments WHERE doctor=? AND date=? AND time=? AND status='Booked'", (doc, iso(d), t)).fetchone():
        fail(f"{doc} is already booked at {t} on {iso(d)}. Choose another slot.")
    if c.execute("SELECT 1 FROM appointments WHERE patient_id=? AND date=? AND time=? AND status='Booked'", (p["id"], iso(d), t)).fetchone():
        fail("This patient already has an appointment at that time.")
    cur = c.execute("INSERT INTO appointments(patient_id,doctor,date,time) VALUES(?,?,?,?)", (p["id"], doc, iso(d), t))
    audit(c, u["name"], u["role"], f"Booked appointment A{cur.lastrowid} for P{p['id']} with {doc}"); return {"message": "Appointment booked."}

def cancel_appt(c, u, aid):
    a = c.execute("SELECT * FROM appointments WHERE id=?", (aid,)).fetchone()
    if not a: fail("Appointment not found.", 404)
    if a["status"] != "Booked": fail("Only booked appointments can be cancelled.")
    c.execute("UPDATE appointments SET status='Cancelled' WHERE id=?", (aid,))
    audit(c, u["name"], u["role"], f"Cancelled appointment A{aid}"); return {"message": "Appointment cancelled."}

def check_medicine(c, u, b):
    p = pid_ok(c, b.get("patient_id"))
    m = c.execute("SELECT * FROM medicines WHERE id=?", (b.get("medicine_id"),)).fetchone()
    if not m: fail("Choose a medicine.")
    hit = allergy_hit(p, m["name"])
    if hit:
        audit(c, u["name"], u["role"], f"Allergy warning: {m['name']} blocked for P{p['id']}")
        fail(f"ALLERGY WARNING: {p['name']} is allergic to {hit}. {m['name']} cannot be prescribed.")
    return {"message": "ok"}

def finish_consult(c, u, aid, b):
    a = c.execute("SELECT * FROM appointments WHERE id=?", (aid,)).fetchone()
    if not a or a["doctor"] != u["role"]: fail("Appointment not found.", 404)
    if a["status"] != "Booked": fail("This appointment is already closed.")
    if a["date"] != iso(today()): fail("A consultation can be started only on the day of the appointment.")
    notes = str(b.get("notes", "")).strip()[:1000]
    if not notes: fail("Write the diagnosis / consultation notes first.")
    p = pid_ok(c, a["patient_id"]); items = b.get("items") or []; seen = set(); clean = []
    if not isinstance(items, list) or len(items) > 20: fail("Invalid prescription.")
    for it in items:
        m = c.execute("SELECT * FROM medicines WHERE id=?", (it.get("medicine_id"),)).fetchone()
        if not m: fail("Choose a medicine.")
        try: q = int(it.get("qty"))
        except Exception: fail("Enter a valid quantity.")
        dose = str(it.get("dosage", "")).strip()[:100]
        if q <= 0 or q > 1000: fail("Enter a valid quantity.")
        if not dose: fail("Enter dosage instructions.")
        if m["id"] in seen: fail(f"{m['name']} is already in this prescription.")
        hit = allergy_hit(p, m["name"])
        if hit: fail(f"ALLERGY WARNING: {p['name']} is allergic to {hit}. {m['name']} cannot be prescribed.")
        seen.add(m["id"]); clean.append((m["id"], q, dose))
    c.execute("UPDATE appointments SET status='Completed', notes=? WHERE id=?", (notes, aid))
    fee = DOCTORS[a["doctor"]][1]
    c.execute("INSERT INTO charges(patient_id,category,description,amount,created) VALUES(?,?,?,?,?)", (p["id"], "Consultation", f"{a['doctor']} consultation", fee, iso(today())))
    rid = None
    if clean:
        rid = c.execute("INSERT INTO prescriptions(patient_id,doctor,date,appointment_id) VALUES(?,?,?,?)", (p["id"], a["doctor"], iso(today()), aid)).lastrowid
        c.executemany("INSERT INTO prescription_items(prescription_id,medicine_id,qty,dosage) VALUES(?,?,?,?)", [(rid, m, q, d) for m, q, d in clean])
    audit(c, u["name"], u["role"], f"Completed consultation A{aid} for P{p['id']}" + (f"; prescription R{rid}" if rid else ""))
    return {"message": "Consultation completed." + (" Prescription sent to the pharmacy." if rid else "")}

def dispense(c, u, rid):
    r = c.execute("SELECT * FROM prescriptions WHERE id=?", (rid,)).fetchone()
    if not r: fail("Prescription not found.", 404)
    if r["status"] != "Pending": fail("This prescription is already dispensed.")
    items = c.execute("SELECT i.*, m.name, m.stock, m.price FROM prescription_items i JOIN medicines m ON m.id=i.medicine_id WHERE prescription_id=?", (rid,)).fetchall()
    short = [f"{i['name']}: need {i['qty']}, only {i['stock']} available" for i in items if i["stock"] < i["qty"]]
    if short: fail("Cannot dispense. " + "; ".join(short) + ". Restock first.")
    for i in items:
        c.execute("UPDATE medicines SET stock=stock-? WHERE id=?", (i["qty"], i["medicine_id"]))
        c.execute("INSERT INTO charges(patient_id,category,description,amount,created) VALUES(?,?,?,?,?)",
                  (r["patient_id"], "Medicine", f"{i['name']} x {i['qty']} (R{rid})", round(i["qty"] * i["price"], 2), iso(today())))
    c.execute("UPDATE prescriptions SET status='Dispensed' WHERE id=?", (rid,))
    audit(c, u["name"], u["role"], f"Dispensed prescription R{rid}"); return {"message": f"Prescription R{rid} dispensed. Stock updated and charges added to the bill."}

def add_medicine(c, u, b):
    name = str(b.get("name", "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .+/-]{1,40}", name): fail("Enter a valid medicine name.")
    try: stock, price, reorder = int(b.get("stock")), float(b.get("price")), int(b.get("reorder"))
    except Exception: fail("Enter valid stock, price and reorder level.")
    if stock < 0 or price <= 0 or reorder < 0: fail("Enter valid stock, price and reorder level.")
    if c.execute("SELECT 1 FROM medicines WHERE lower(name)=lower(?)", (name,)).fetchone(): fail("This medicine already exists.")
    c.execute("INSERT INTO medicines(name,stock,price,reorder) VALUES(?,?,?,?)", (name, stock, price, reorder))
    audit(c, u["name"], u["role"], f"Added medicine {name}"); return {"message": f"{name} added to stock."}

def restock(c, u, mid, b):
    m = c.execute("SELECT * FROM medicines WHERE id=?", (mid,)).fetchone()
    if not m: fail("Medicine not found.", 404)
    try: q = int(b.get("qty"))
    except Exception: fail("Enter a valid quantity to add.")
    if q <= 0 or q > 100000: fail("Enter a valid quantity to add.")
    c.execute("UPDATE medicines SET stock=stock+? WHERE id=?", (q, mid))
    audit(c, u["name"], u["role"], f"Restocked {m['name']} +{q}"); return {"message": f"{m['name']} restocked by {q}."}

def remove_medicine(c, u, mid):
    m = c.execute("SELECT * FROM medicines WHERE id=?", (mid,)).fetchone()
    if not m: fail("Medicine not found.", 404)
    if c.execute("SELECT 1 FROM prescription_items WHERE medicine_id=?", (mid,)).fetchone():
        fail(f"Cannot remove {m['name']}: it is used in prescriptions.")
    c.execute("DELETE FROM medicines WHERE id=?", (mid,)); audit(c, u["name"], u["role"], f"Removed medicine {m['name']}")
    return {"message": f"{m['name']} removed."}

def admit(c, u, bid, b):
    bed = c.execute("SELECT * FROM beds WHERE id=?", (bid,)).fetchone()
    if not bed: fail("Bed not found.", 404)
    p = pid_ok(c, b.get("patient_id")); d = valid_date(b.get("admitted"), "admission date")
    try: exp = int(b.get("expected_days"))
    except Exception: fail("Enter the expected stay in days (1 to 60).")
    if bed["patient_id"]: fail("This bed is already occupied.")
    if d > today() or d < today() - dt.timedelta(days=30): fail("Admission date must be within the last 30 days and not in the future.")
    if not 1 <= exp <= 60: fail("Enter the expected stay in days (1 to 60).")
    if c.execute("SELECT id FROM beds WHERE patient_id=?", (p["id"],)).fetchone(): fail(f"{p['name']} is already admitted.")
    c.execute("UPDATE beds SET patient_id=?, admitted=?, expected_days=? WHERE id=?", (p["id"], iso(d), exp, bid))
    audit(c, u["name"], u["role"], f"Admitted P{p['id']} to bed {bid}"); return {"message": f"{p['name']} admitted to bed {bid}."}

def discharge(c, u, bid):
    bed = c.execute("SELECT * FROM beds WHERE id=?", (bid,)).fetchone()
    if not bed or not bed["patient_id"]: fail("Bed is not occupied.")
    n = max(1, (today() - dt.date.fromisoformat(bed["admitted"])).days); amt = n * RATE[bed["ward"]]
    p = c.execute("SELECT name FROM patients WHERE id=?", (bed["patient_id"],)).fetchone()
    c.execute("INSERT INTO charges(patient_id,category,description,amount,created) VALUES(?,?,?,?,?)",
              (bed["patient_id"], "Bed", f"{bed['ward']} bed {bid}, {bed['admitted']} to {iso(today())} ({n} night(s))", amt, iso(today())))
    c.execute("UPDATE beds SET patient_id=NULL, admitted=NULL, expected_days=NULL WHERE id=?", (bid,))
    audit(c, u["name"], u["role"], f"Discharged P{bed['patient_id']} from bed {bid}; bed charge {inr(amt)}")
    return {"message": f"{p['name']} discharged after {n} night(s). Bed charge {inr(amt)} added."}

def gen_bill(c, u, b):
    p = pid_ok(c, b.get("patient_id"))
    if c.execute("SELECT 1 FROM beds WHERE patient_id=?", (p["id"],)).fetchone(): fail("Discharge the patient from the bed before generating the bill.")
    cs = c.execute("SELECT * FROM charges WHERE patient_id=? ORDER BY id", (p["id"],)).fetchall()
    if not cs: fail("No pending charges for this patient.")
    total = round(sum(x["amount"] for x in cs), 2)
    bid = c.execute("INSERT INTO bills(patient_id,date,total) VALUES(?,?,?)", (p["id"], iso(today()), total)).lastrowid
    c.executemany("INSERT INTO bill_items(bill_id,category,description,amount) VALUES(?,?,?,?)", [(bid, x["category"], x["description"], x["amount"]) for x in cs])
    c.execute("DELETE FROM charges WHERE patient_id=?", (p["id"],))
    audit(c, u["name"], u["role"], f"Generated bill B{bid} for P{p['id']} total {inr(total)}"); return {"message": "Bill generated. It is unpaid until payment is recorded."}

def pay_bill(c, u, bid, b):
    bl = c.execute("SELECT * FROM bills WHERE id=?", (bid,)).fetchone()
    if not bl: fail("Bill not found.", 404)
    if bl["status"] == "Paid": fail("This bill is already paid.")
    mode = b.get("mode")
    if mode not in MODES: fail("Choose a payment mode.")
    c.execute("UPDATE bills SET status='Paid', mode=?, paid_date=? WHERE id=?", (mode, iso(today()), bid))
    audit(c, u["name"], u["role"], f"Payment recorded for bill B{bid} ({mode})"); return {"message": f"Payment of {inr(bl['total'])} recorded by {mode}."}

# ---------------------------------------------------------------- read models
def rows(c, sql, *a): return [dict(r) for r in c.execute(sql, a).fetchall()]

def get_state(c, u):
    mods = MODULES[u["role"]]; role = u["role"]; s = {"today": iso(today()), "now": dt.datetime.now().strftime("%H:%M"),
        "doctors": [{"name": k, "speciality": v[0], "fee": v[1], "suggested": v[2]} for k, v in DOCTORS.items()],
        "slots": SLOTS, "rates": RATE, "modes": MODES}
    full = role in ("Manager", "Receptionist")
    pat = rows(c, """SELECT p.id,p.name,p.age,p.gender,p.phone,p.allergy,
        (SELECT id FROM beds WHERE patient_id=p.id) AS bed,
        COALESCE((SELECT SUM(amount) FROM charges WHERE patient_id=p.id),0) AS pending FROM patients p ORDER BY p.id""")
    if not full:
        for p in pat: p.pop("phone")
    s["patients"] = pat
    if "patients" in mods or "appointments" in mods or "mypatients" in mods or "beds" in mods or "billing" in mods or "pharmacy" in mods: pass
    if "appointments" in mods:
        s["appointments"] = rows(c, "SELECT a.*, p.name AS patient FROM appointments a JOIN patients p ON p.id=a.patient_id ORDER BY a.date DESC, a.time DESC")
    if "mypatients" in mods:
        s["appointments"] = rows(c, "SELECT a.*, p.name AS patient, p.age, p.gender, p.phone, p.allergy FROM appointments a JOIN patients p ON p.id=a.patient_id WHERE a.doctor=? AND a.date>=? AND a.status='Booked' ORDER BY a.date,a.time", role, iso(today()))
        for a in s["appointments"]: a.pop("phone", None)
        s["my_rx"] = rx_list(c, "WHERE r.doctor=?", role)
    if "pharmacy" in mods or "mypatients" in mods:
        s["medicines"] = rows(c, "SELECT * FROM medicines ORDER BY id")
    if "pharmacy" in mods: s["rx"] = rx_list(c, "")
    if "beds" in mods: s["beds"] = rows(c, "SELECT b.*, p.name AS patient FROM beds b LEFT JOIN patients p ON p.id=b.patient_id ORDER BY b.ward DESC, b.id")
    if "billing" in mods:
        s["charges"] = rows(c, "SELECT * FROM charges ORDER BY id")
        bl = rows(c, "SELECT b.*, p.name AS patient FROM bills b JOIN patients p ON p.id=b.patient_id ORDER BY b.id DESC")
        for b in bl: b["items"] = rows(c, "SELECT category,description,amount FROM bill_items WHERE bill_id=?", b["id"])
        s["bills"] = bl
    return s

def rx_list(c, where, *a):
    r = rows(c, f"SELECT r.*, p.name AS patient FROM prescriptions r JOIN patients p ON p.id=r.patient_id {where} ORDER BY r.id DESC", *a)
    for x in r: x["items"] = rows(c, "SELECT i.qty,i.dosage,m.name FROM prescription_items i JOIN medicines m ON m.id=i.medicine_id WHERE prescription_id=?", x["id"])
    return r

def reports(c, u):
    t = today(); one = lambda q, *a: c.execute(q, a).fetchone()[0]
    occ, tot = one("SELECT COUNT(*) FROM beds WHERE patient_id IS NOT NULL"), one("SELECT COUNT(*) FROM beds")
    rev = one("SELECT COALESCE(SUM(total),0) FROM bills WHERE status='Paid'")
    unpaid = one("SELECT COALESCE(SUM(total),0) FROM bills WHERE status='Unpaid'"); unpaid_n = one("SELECT COUNT(*) FROM bills WHERE status='Unpaid'")
    pending = one("SELECT COALESCE(SUM(amount),0) FROM charges") + unpaid
    low = rows(c, "SELECT * FROM medicines WHERE stock<=reorder ORDER BY name")
    cat = {r["category"]: r["s"] for r in c.execute("SELECT i.category, SUM(i.amount) s FROM bill_items i JOIN bills b ON b.id=i.bill_id WHERE b.status='Paid' GROUP BY i.category")}
    days = [iso(t - dt.timedelta(days=i)) for i in range(6, -1, -1)]
    per_day = {r["paid_date"]: r["s"] for r in c.execute("SELECT paid_date, SUM(total) s FROM bills WHERE status='Paid' GROUP BY paid_date")}
    ages = [("0-17", 0, 17), ("18-40", 18, 40), ("41-60", 41, 60), ("61+", 61, 200)]
    wards = []
    for w in ("General", "ICU", "Emergency"):
        wards.append({"ward": w, "occupied": one("SELECT COUNT(*) FROM beds WHERE ward=? AND patient_id IS NOT NULL", w), "total": one("SELECT COUNT(*) FROM beds WHERE ward=?", w)})
    alerts = []
    for m in low: alerts.append(f"{m['name']} is " + ("out of stock" if m["stock"] <= 0 else f"low ({m['stock']} left, reorder level {m['reorder']})") + ". Restock it.")
    for w in wards:
        if w["total"] and w["occupied"] == w["total"]: alerts.append(f"{w['ward']} beds are all full. Arrange transfers or extra beds.")
    for b in c.execute("SELECT b.*, p.name FROM beds b JOIN patients p ON p.id=b.patient_id"):
        if (t - dt.date.fromisoformat(b["admitted"])).days + 1 > b["expected_days"]:
            alerts.append(f"{b['name']} (bed {b['id']}) has stayed longer than the expected {b['expected_days']} days.")
    if unpaid_n: alerts.append(f"{unpaid_n} bill(s) are unpaid ({inr(unpaid)}).")
    pr = one("SELECT COUNT(*) FROM prescriptions WHERE status='Pending'")
    if pr: alerts.append(f"{pr} prescription(s) are waiting at the pharmacy.")
    bk = one("SELECT COUNT(*) FROM appointments WHERE date=? AND status='Booked'", iso(t))
    if bk: alerts.append(f"{bk} appointment(s) today are still waiting for the doctor.")
    return {
        "kpi": {"patients": one("SELECT COUNT(*) FROM patients"), "appointments_today": one("SELECT COUNT(*) FROM appointments WHERE date=? AND status!='Cancelled'", iso(t)),
                "occupancy": round(occ / tot * 100) if tot else 0, "revenue": rev, "outstanding": pending, "low_stock": len(low)},
        "revenue_by_type": [{"label": k, "value": cat.get(k, 0)} for k in ("Consultation", "Medicine", "Bed")],
        "bills": [{"label": "Paid", "value": rev}, {"label": "Unpaid", "value": unpaid}],
        "revenue_7d": [{"label": d[5:], "value": per_day.get(d, 0)} for d in days],
        "appts_by_doctor": [{"label": d, "value": one("SELECT COUNT(*) FROM appointments WHERE doctor=?", d)} for d in DOCTORS],
        "appt_status": [{"label": s, "value": one("SELECT COUNT(*) FROM appointments WHERE status=?", s)} for s in ("Booked", "Completed", "Cancelled")],
        "age_groups": [{"label": l, "value": one("SELECT COUNT(*) FROM patients WHERE age BETWEEN ? AND ?", a, b)} for l, a, b in ages],
        "wards": wards, "stock": rows(c, "SELECT name,stock,reorder FROM medicines ORDER BY id"),
        "top_medicines": rows(c, "SELECT m.name, SUM(i.qty) q FROM prescription_items i JOIN medicines m ON m.id=i.medicine_id GROUP BY m.id ORDER BY q DESC LIMIT 3"),
        "alerts": alerts}

def audit_view(c):
    return {"intact": verify_audit(c), "total": c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0],
            "entries": rows(c, "SELECT ts,username,role,action,hash FROM audit_log ORDER BY id DESC LIMIT 100")}

def sample_data(c, u):
    reset(c, u, quiet=True)
    t = today(); D = lambda n: iso(t - dt.timedelta(days=n))
    names = [("Rahul Menon", 30, "Male", "Penicillin"), ("Priya Nair", 8, "Female", ""), ("Kiran Rao", 67, "Male", ""), ("Sneha Iyer", 35, "Female", ""),
             ("Mohammed Faiz", 45, "Male", ""), ("Lakshmi Devi", 72, "Female", ""), ("Arjun Das", 19, "Male", ""), ("Divya Menon", 41, "Female", ""),
             ("Vikram Singh", 58, "Male", ""), ("Meera Joshi", 29, "Female", "")]
    for i, (n, a, g, al) in enumerate(names): c.execute("INSERT INTO patients(name,age,gender,phone,allergy,created) VALUES(?,?,?,?,?,?)", (n, a, g, f"98765432{10 + i}", al, D(i)))
    docs, st, sl = list(DOCTORS), ["Completed", "Completed", "Completed", "Booked", "Completed", "Cancelled"], SLOTS
    used = set()
    for i in range(18):
        key = (docs[i % 3], D(i % 5), sl[(i * 2) % 7])
        if key in used: continue
        used.add(key); pid = i % 12 + 1; s_ = st[i % 6]
        if s_ == "Booked" and key[1] != iso(t): s_ = "Completed"
        try: c.execute("INSERT INTO appointments(patient_id,doctor,date,time,status) VALUES(?,?,?,?,?)", (pid, key[0], key[1], key[2], s_))
        except sqlite3.IntegrityError: pass
    for bed, pid, n, exp in (("G1", 3, 2, 5), ("G2", 5, 4, 3), ("I1", 2, 3, 2), ("E1", 8, 1, 2), ("G4", 11, 1, 4)):
        c.execute("UPDATE beds SET patient_id=?, admitted=?, expected_days=? WHERE id=?", (pid, D(n), exp, bed))
    c.execute("UPDATE medicines SET stock=8 WHERE name='Insulin'"); c.execute("UPDATE medicines SET stock=12 WHERE name='IV Saline'")
    bills = [(1, 6, "Cash", [("Consultation", "Dr. Mehta consultation", 300), ("Medicine", "Paracetamol x 10", 20)]),
             (6, 5, "UPI", [("Consultation", "Dr. Rao consultation", 500), ("Medicine", "Aspirin 75 mg x 30", 60)]),
             (7, 4, "Card", [("Consultation", "Dr. Iyer consultation", 400), ("Bed", "General bed 2 nights", 1600)]),
             (9, 3, "UPI", [("Consultation", "Dr. Mehta consultation", 300), ("Medicine", "Cetirizine x 5", 15)]),
             (10, 2, "Insurance", [("Consultation", "Dr. Rao consultation", 500), ("Bed", "ICU bed 2 nights", 8000)]),
             (12, 1, "Cash", [("Consultation", "Dr. Iyer consultation", 400), ("Medicine", "Calcium tablets x 30", 150)]),
             (4, 0, None, [("Consultation", "Dr. Mehta consultation", 300)]),
             (6, 0, None, [("Consultation", "Dr. Rao consultation", 500), ("Medicine", "Atorvastatin x 30", 240)])]
    for pid, n, mode, items in bills:
        bid = c.execute("INSERT INTO bills(patient_id,date,total,status,mode,paid_date) VALUES(?,?,?,?,?,?)", (pid, D(n), sum(x[2] for x in items), "Paid" if mode else "Unpaid", mode, D(n) if mode else None)).lastrowid
        c.executemany("INSERT INTO bill_items(bill_id,category,description,amount) VALUES(?,?,?,?)", [(bid, *x) for x in items])
    r1 = c.execute("INSERT INTO prescriptions(patient_id,doctor,date,status) VALUES(2,'Dr. Rao',?,'Dispensed')", (iso(t),)).lastrowid
    c.execute("INSERT INTO prescription_items(prescription_id,medicine_id,qty,dosage) VALUES(?,6,30,'1 tablet daily')", (r1,)); c.execute("INSERT INTO prescription_items(prescription_id,medicine_id,qty,dosage) VALUES(?,7,30,'1 tablet at night')", (r1,))
    r2 = c.execute("INSERT INTO prescriptions(patient_id,doctor,date,status) VALUES(5,'Dr. Iyer',?,'Pending')", (iso(t),)).lastrowid
    c.execute("INSERT INTO prescription_items(prescription_id,medicine_id,qty,dosage) VALUES(?,8,10,'1 tablet twice daily')", (r2,))
    audit(c, u["name"], u["role"], "Loaded sample data"); return {"message": "Sample data loaded."}

def reset(c, u, quiet=False):
    for t in ("bill_items", "bills", "charges", "prescription_items", "prescriptions", "appointments", "beds", "patients", "medicines"): c.execute(f"DELETE FROM {t}")
    c.execute("DELETE FROM sqlite_sequence WHERE name IN ('patients','appointments','medicines','prescriptions','prescription_items','charges','bills','bill_items')")
    seed_base(c)
    if not quiet: audit(c, u["name"], u["role"], "Reset all hospital data")
    return {"message": "Data reset to the starting sample data."}

# ---------------------------------------------------------------- routing
# (method, regex, module required or None for any signed-in user, handler(c,u,body,*groups))
def _doctor(c, u, b, aid): return finish_consult(c, u, int(aid), b)
ROUTES = [
    ("GET", r"/api/state", None, lambda c, u, b: get_state(c, u)),
    ("GET", r"/api/reports", "reports", lambda c, u, b: reports(c, u)),
    ("GET", r"/api/audit", "audit", lambda c, u, b: audit_view(c)),
    ("POST", r"/api/password", None, lambda c, u, b: change_password(c, u, b)),
    ("POST", r"/api/patients", "patients", add_patient),
    ("POST", r"/api/appointments", "appointments", book),
    ("POST", r"/api/appointments/(\d+)/cancel", "appointments", lambda c, u, b, i: cancel_appt(c, u, int(i))),
    ("POST", r"/api/check-medicine", "mypatients", check_medicine),
    ("POST", r"/api/appointments/(\d+)/consult", "mypatients", _doctor),
    ("POST", r"/api/prescriptions/(\d+)/dispense", "pharmacy", lambda c, u, b, i: dispense(c, u, int(i))),
    ("POST", r"/api/medicines", "pharmacy", add_medicine),
    ("POST", r"/api/medicines/(\d+)/restock", "pharmacy", lambda c, u, b, i: restock(c, u, int(i), b)),
    ("DELETE", r"/api/medicines/(\d+)", "pharmacy", lambda c, u, b, i: remove_medicine(c, u, int(i))),
    ("POST", r"/api/beds/([A-Z]\d)/admit", "beds", lambda c, u, b, i: admit(c, u, i, b)),
    ("POST", r"/api/beds/([A-Z]\d)/discharge", "beds", lambda c, u, b, i: discharge(c, u, i)),
    ("POST", r"/api/bills", "billing", gen_bill),
    ("POST", r"/api/bills/(\d+)/pay", "billing", lambda c, u, b, i: pay_bill(c, u, int(i), b)),
    ("POST", r"/api/admin/sample", "audit", lambda c, u, b: sample_data(c, u)),
    ("POST", r"/api/admin/reset", "audit", lambda c, u, b: reset(c, u)),
]
STATIC_FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "application/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}
for _m in ("reports", "patients", "appointments", "beds", "pharmacy", "billing", "audit", "mypatients"):
    STATIC_FILES["/" + _m] = STATIC_FILES["/" + _m + ".html"] = (_m + ".html", "text/html; charset=utf-8")
CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"

class Handler(BaseHTTPRequestHandler):
    server_version = "HospitalMIS"
    def log_message(self, fmt, *a):
        if os.environ.get("MIS_QUIET") != "1": sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % a))
    def _send(self, status, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", CSP); self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY"); self.send_header("Referrer-Policy", "no-referrer"); self.send_header("Cache-Control", "no-store")
        for k, v in (extra or []): self.send_header(k, v)
        self.end_headers(); self.wfile.write(data)
    def _token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sid": return v
        return None
    def _handle(self, method):
        path = urlparse(self.path).path
        if method == "GET" and path in STATIC_FILES:
            f, ct = STATIC_FILES[path]
            try:
                with open(os.path.join(STATIC, f), "rb") as fh: return self._send(200, fh.read(), ct)
            except FileNotFoundError: return self._send(404, {"error": "Not found"})
        if not path.startswith("/api/"): return self._send(404, {"error": "Not found"})
        try:
            body = {}
            if method in ("POST", "DELETE"):
                if self.headers.get("X-Requested-With") != "HospitalMIS": fail("Blocked: missing security header.", 403)
                n = int(self.headers.get("Content-Length") or 0)
                if n > 65536: fail("Request too large.", 413)
                if n:
                    try: body = json.loads(self.rfile.read(n).decode() or "{}")
                    except Exception: fail("Invalid JSON.")
                    if not isinstance(body, dict): fail("Invalid JSON.")
            with WRITE_LOCK:
                c = connect()
                try:
                    if method == "POST" and path == "/api/login":
                        token, user = login(c, body)
                        return self._send(200, {"user": user}, extra=[("Set-Cookie", f"sid={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=86400")])
                    if method == "POST" and path == "/api/logout":
                        u = session_user(c, self._token())
                        if u:
                            c.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],)); audit(c, u["name"], u["role"], "Signed out"); c.commit()
                        return self._send(200, {"message": "Signed out."}, extra=[("Set-Cookie", "sid=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")])
                    u = session_user(c, self._token())
                    if path == "/api/me" and method == "GET":
                        if not u: fail("Not signed in.", 401)
                        return self._send(200, {"user": {"username": u["username"], "name": u["name"], "role": u["role"], "modules": MODULES[u["role"]]}})
                    for m, rx, mod, fn in ROUTES:
                        mt = re.fullmatch(rx, path)
                        if m == method and mt:
                            if not u: fail("Please sign in.", 401)
                            if mod and mod not in MODULES[u["role"]]:
                                audit(c, u["name"], u["role"], f"Access denied: {method} {path}"); c.commit(); fail("You do not have permission for this action.", 403)
                            try:
                                res = fn(c, u, body, *mt.groups()); c.commit()
                            except ApiError: c.rollback(); raise
                            except sqlite3.IntegrityError as e: c.rollback(); fail("Could not save: " + ("this slot is already taken." if "uq_" in str(e) else "data conflict."), 409)
                            return self._send(200, res)
                    fail("Not found.", 404)
                finally: c.close()
        except ApiError as e: self._send(e.status, {"error": e.msg})
        except Exception as e:
            sys.stderr.write("ERROR %r\n" % (e,)); self._send(500, {"error": "Server error."})
    def do_GET(self): self._handle("GET")
    def do_POST(self): self._handle("POST")
    def do_DELETE(self): self._handle("DELETE")

def main():
    init_db()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Hospital MIS running at http://localhost:{PORT}   (database: {DB_PATH})\nPress Ctrl+C to stop.")
    try: srv.serve_forever()
    except KeyboardInterrupt: print("\nStopped.")

if __name__ == "__main__": main()
