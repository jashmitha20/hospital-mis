-- Hospital MIS database schema (SQLite). Created automatically by server.py on first run.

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
