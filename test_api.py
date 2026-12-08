#!/usr/bin/env python3
"""Automated API tests for the Hospital MIS backend.  Run:  python test_api.py
Starts the server on a temporary database, runs all tests, prints PASS/FAIL."""
import os, sys, json, time, subprocess, tempfile, urllib.request, urllib.error, datetime as dt
PORT = 8765; BASE = f"http://127.0.0.1:{PORT}"
tmp = tempfile.mkdtemp(); env = dict(os.environ, MIS_DB=os.path.join(tmp, "t.db"), PORT=str(PORT), MIS_QUIET="1", MIS_IDLE="3", MIS_LOCK="2")
srv = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2.5)
class S:
    def __init__(s): s.cookie = None
    def call(s, method, path, body=None, csrf=True):
        h = {"Content-Type": "application/json"}
        if csrf: h["X-Requested-With"] = "HospitalMIS"
        if s.cookie: h["Cookie"] = s.cookie
        req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
        try: r = urllib.request.urlopen(req); code, data = r.status, json.loads(r.read() or b"{}"); ck = r.headers.get("Set-Cookie")
        except urllib.error.HTTPError as e: code, data, ck = e.code, json.loads(e.read() or b"{}"), None
        if ck and ck.startswith("sid=") and "Max-Age=0" not in ck: s.cookie = ck.split(";")[0]
        return code, data
    def login(s, u, p): return s.call("POST", "/api/login", {"username": u, "password": p})
res = []
def T(name, ok, info=""): res.append(ok); print(("PASS" if ok else "FAIL"), "-", name, ("| " + str(info)[:110]) if info else "")
today = dt.date.today(); iso = today.isoformat()
try:
    a = S(); c, d = a.call("GET", "/api/state"); T("Unauthenticated request is rejected (401)", c == 401, d)
    c, d = a.login("manager", "bad"); T("Wrong password rejected", c == 401, d.get("error"))
    a.login("manager", "bad"); c, d = a.login("manager", "bad"); T("Account locked after 3 failed attempts (429)", c == 429, d.get("error"))
    c, d = a.login("manager", "Manager@123"); T("Locked account refuses even the right password", c == 429)
    time.sleep(2.3); c, d = a.login("manager", "Manager@123"); T("Login succeeds after lock expires; role returned", c == 200 and d["user"]["role"] == "Manager", d.get("user"))
    c, d = a.login("' OR '1'='1", "x"); T("SQL injection in username does not log in", c == 401)
    c, d = a.call("POST", "/api/patients", {"name": "X Y", "age": 5, "gender": "Male", "phone": "9876500000"}, csrf=False); T("Request without security header blocked (CSRF)", c == 403, d.get("error"))
    r = S(); r.login("reception", "Reception@123")
    c, d = r.call("POST", "/api/patients", {"name": "Rahul Menon", "age": 30, "gender": "Male", "phone": "9988776655", "allergy": "Penicillin"}); T("Register valid patient", c == 200 and d["id"] == 3, d.get("message"))
    c, d = r.call("POST", "/api/patients", {"name": "R2D2", "age": 30, "gender": "Male", "phone": "9988776650"}); T("Invalid name rejected", c == 400, d.get("error"))
    c, d = r.call("POST", "/api/patients", {"name": "Test User", "age": 30, "gender": "Male", "phone": "1234567890"}); T("Invalid mobile rejected", c == 400, d.get("error"))
    c, d = r.call("POST", "/api/patients", {"name": "rahul menon", "age": 30, "gender": "Male", "phone": "9988776655"}); T("Duplicate patient rejected", c == 400 and "already registered" in d["error"], d.get("error"))
    c, d = r.call("POST", "/api/patients", {"name": "Old Man", "age": 150, "gender": "Male", "phone": "9988776611"}); T("Age 150 rejected", c == 400)
    c, d = r.call("POST", "/api/patients", {"name": "Robert'); DROP TABLE patients;--", "age": 30, "gender": "Male", "phone": "9988776622"}); T("SQL injection in name rejected by validation", c == 400)
    c, d = r.call("GET", "/api/state"); T("Patient table still intact after injection attempt", len(d["patients"]) == 3, len(d["patients"]))
    nxt = (today + dt.timedelta(days=1)).isoformat()
    c, d = r.call("POST", "/api/appointments", {"patient_id": 1, "doctor": "Dr. Mehta", "date": nxt, "time": "09:00"}); T("Book valid appointment", c == 200, d.get("message") or d.get("error"))
    c, d = r.call("POST", "/api/appointments", {"patient_id": 2, "doctor": "Dr. Mehta", "date": nxt, "time": "09:00"}); T("Double booking of doctor slot rejected", c == 400 and "already booked" in d["error"], d.get("error"))
    c, d = r.call("POST", "/api/appointments", {"patient_id": 2, "doctor": "Dr. Rao", "date": (today - dt.timedelta(days=1)).isoformat(), "time": "10:00"}); T("Past date rejected", c == 400)
    c, d = r.call("POST", "/api/appointments", {"patient_id": 2, "doctor": "Dr. Rao", "date": (today + dt.timedelta(days=90)).isoformat(), "time": "10:00"}); T("Date beyond two months rejected", c == 400)
    c, d = r.call("POST", "/api/appointments", {"patient_id": 2, "doctor": "Dr. Rao", "date": iso, "time": "16:00"})
    if c == 400 and "passed" in d.get("error", ""):
        c, d = r.call("POST", "/api/appointments", {"patient_id": 2, "doctor": "Dr. Rao", "date": nxt, "time": "10:00"})
    T("Book Aryan with Dr. Rao", c == 200, d.get("error"))
    c, d = r.call("POST", "/api/bills", {"patient_id": 1}); T("Receptionist cannot access billing (403)", c == 403, d.get("error"))
    n = S(); n.login("nurse", "Nurse@1234"); c, d = n.call("POST", "/api/patients", {"name": "Zed Zed", "age": 5, "gender": "Male", "phone": "9876500001"}); T("Nurse cannot register patients (403)", c == 403)
    c, d = n.call("GET", "/api/reports"); T("Nurse cannot view reports (403)", c == 403)
    # same-day consultation: create appointment for today via sqlite directly is not allowed; use a slot later today if possible
    import sqlite3
    db = sqlite3.connect(env["MIS_DB"]); db.execute("INSERT INTO appointments(patient_id,doctor,date,time) VALUES(2,'Dr. Rao',?,'10:00')", (iso,)); db.commit(); aid = db.execute("SELECT MAX(id) FROM appointments").fetchone()[0]; db.close()
    dr = S(); dr.login("drrao", "DrRao@12345")
    c, d = dr.call("POST", "/api/appointments/%d/consult" % aid, {"notes": "", "items": []}); T("Empty diagnosis notes rejected", c == 400, d.get("error"))
    c, d = dr.call("POST", "/api/check-medicine", {"patient_id": 2, "medicine_id": 2}); T("Allergy check blocks Amoxicillin for Aryan", c == 400 and "ALLERGY" in d["error"], d.get("error"))
    c, d = dr.call("POST", "/api/appointments/%d/consult" % aid, {"notes": "x", "items": [{"medicine_id": 2, "qty": 5, "dosage": "1 daily"}]}); T("Consultation with allergic medicine rejected", c == 400 and "ALLERGY" in d["error"])
    c, d = dr.call("POST", "/api/appointments/%d/consult" % aid, {"notes": "x", "items": [{"medicine_id": 6, "qty": 5, "dosage": "1"}, {"medicine_id": 6, "qty": 5, "dosage": "1"}]}); T("Duplicate medicine rejected", c == 400)
    c, d = dr.call("POST", "/api/appointments/%d/consult" % aid, {"notes": "Hypertension.", "items": [{"medicine_id": 6, "qty": 30, "dosage": "1 tablet daily"}, {"medicine_id": 7, "qty": 30, "dosage": "1 at night"}]}); T("Complete consultation with prescription", c == 200, d.get("message") or d.get("error"))
    dm = S(); dm.login("drmehta", "DrMehta@123"); c, d = dm.call("POST", "/api/appointments/%d/consult" % aid, {"notes": "x", "items": []}); T("Another doctor cannot close this appointment", c == 404)
    p = S(); p.login("pharmacist", "Pharmacist@123"); c, d = p.call("GET", "/api/state"); rx = d["rx"][0]; T("Prescription visible to pharmacy as Pending", rx["status"] == "Pending" and len(rx["items"]) == 2)
    c, d = p.call("POST", "/api/prescriptions/%d/dispense" % rx["id"]); T("Dispense prescription", c == 200, d.get("message") or d.get("error"))
    c, d = p.call("GET", "/api/state"); st = {m["name"]: m["stock"] for m in d["medicines"]}; T("Stock reduced (Aspirin 100->70, Atorvastatin 50->20)", st["Aspirin 75 mg"] == 70 and st["Atorvastatin"] == 20, st)
    c, d = p.call("POST", "/api/prescriptions/%d/dispense" % rx["id"]); T("Cannot dispense twice", c == 400)
    c, d = p.call("DELETE", "/api/medicines/6"); T("Cannot remove medicine used in prescriptions", c == 400, d.get("error"))
    c, d = p.call("POST", "/api/medicines", {"name": "Omeprazole", "stock": 8, "price": 6, "reorder": 15}); T("Add new medicine", c == 200)
    c, d = n.call("POST", "/api/beds/I1/admit", {"patient_id": 2, "admitted": (today - dt.timedelta(days=3)).isoformat(), "expected_days": 2}); T("Admit patient to ICU bed", c == 200, d.get("message") or d.get("error"))
    c, d = n.call("POST", "/api/beds/G1/admit", {"patient_id": 1, "admitted": (today + dt.timedelta(days=2)).isoformat(), "expected_days": 3}); T("Future admission date rejected", c == 400)
    c, d = n.call("POST", "/api/beds/G2/admit", {"patient_id": 2, "admitted": iso, "expected_days": 3}); T("Already admitted patient rejected", c == 400, d.get("error"))
    ac = S(); ac.login("accounts", "Accounts@123"); c, d = ac.call("POST", "/api/bills", {"patient_id": 2}); T("Billing blocked while admitted", c == 400, d.get("error"))
    c, d = n.call("POST", "/api/beds/I1/discharge"); T("Discharge adds 3 nights x 4000 = Rs 12,000", c == 200 and "12,000" in d["message"], d.get("message"))
    c, d = ac.call("POST", "/api/bills", {"patient_id": 2}); T("Generate bill", c == 200, d.get("error"))
    c, d = ac.call("GET", "/api/state"); b = d["bills"][0]; T("Bill total = 500 + 300 + 12000 = 12800", b["total"] == 12800 and b["status"] == "Unpaid", b["total"])
    c, d = ac.call("POST", "/api/bills/%d/pay" % b["id"], {"mode": "Bitcoin"}); T("Invalid payment mode rejected", c == 400)
    c, d = ac.call("POST", "/api/bills/%d/pay" % b["id"], {"mode": "Cash"}); T("Record payment", c == 200, d.get("message"))
    c, d = ac.call("GET", "/api/reports"); T("Reports: revenue = 12800", c == 200 and d["kpi"]["revenue"] == 12800, d["kpi"])
    c, d = a.call("GET", "/api/audit"); T("Audit log chain intact and has entries", c == 200 and d["intact"] and d["total"] > 10, d["total"])
    db = sqlite3.connect(env["MIS_DB"]); db.execute("UPDATE audit_log SET action='HACKED' WHERE id=3"); db.commit(); db.close()
    c, d = a.call("GET", "/api/audit"); T("Tampering with the audit log is detected", c == 200 and d["intact"] is False)
    db = sqlite3.connect(env["MIS_DB"]); pw = db.execute("SELECT hash,salt FROM users WHERE username='manager'").fetchone(); db.close()
    T("Passwords stored as salted PBKDF2 hashes (not plain text)", "Manager@123" not in pw[0] and len(pw[0]) == 64 and len(pw[1]) == 32)
    time.sleep(3.3); c, d = r.call("GET", "/api/state"); T("Session expires after idle timeout (server-side)", c == 401, d.get("error"))
    c, d = a.call("GET", "/api/../server.py"); T("Source files are not exposed", c in (404, 401))
finally:
    srv.terminate()
print("\n%d / %d tests passed" % (sum(res), len(res))); sys.exit(0 if all(res) else 1)
