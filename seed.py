"""LOCAL DEMO DATA ONLY.  Run:  python seed.py

Creates the database and loads synthetic sample people with the published demo passwords.
It refuses to run when APP_ENV=production. For a real deployment use create_admin.py instead.
"""
import os
import random
import sys
from datetime import date, timedelta

import pymysql
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

load_dotenv()

if os.getenv("APP_ENV", "development").lower() == "production":
    sys.exit("seed.py loads demo accounts with published passwords, so it won't run when APP_ENV=production.\n"
             "Create the first admin with:  python create_admin.py")

cfg = dict(host=os.getenv("DB_HOST", "localhost"), port=int(os.getenv("DB_PORT", "3306")),
           user=os.getenv("DB_USER", "root"), password=os.getenv("DB_PASSWORD", ""), autocommit=True)
DB = os.getenv("DB_NAME", "attendance_db")

conn = pymysql.connect(**cfg)
cur = conn.cursor()
for stmt in open(os.path.join(os.path.dirname(__file__), "schema.sql"), encoding="utf8").read().split(";"):
    if stmt.strip():
        cur.execute(stmt.replace("attendance_db", DB))
cur.execute("SELECT COUNT(*) FROM users")
if cur.fetchone()[0]:
    print("Database already has data, skipping demo data.")
    raise SystemExit

random.seed(7)
h = {r: generate_password_hash(p) for r, p in
     {"admin": "Admin@123", "faculty": "Faculty@123", "student": "Student@123"}.items()}


def user(name, email, role):
    cur.execute("INSERT INTO users (name,email,password_hash,role) VALUES (%s,%s,%s,%s)", (name, email, h[role], role))
    return cur.lastrowid


# Everything below is synthetic: invented names, example addresses, no real people.
user("Asha Rao (Admin)", "admin@college.edu", "admin")
fac = [user("Dr. Ravi Kumar", "ravi@college.edu", "faculty"), user("Prof. Meena Iyer", "meena@college.edu", "faculty")]
batches = {}
for name in ("CSE-AIDS A", "CSE-AIDS B"):
    cur.execute("INSERT INTO batches (name, year) VALUES (%s, 2026)", (name,))
    batches[name] = cur.lastrowid

subject_ids = {}
for bname, bid in batches.items():
    for code, sname, f in (("PY101", "Python Programming", fac[0]), ("DS102", "Data Structures", fac[1]),
                           ("ML103", "Machine Learning", fac[0]), ("DB104", "Database Systems", fac[1])):
        cur.execute("INSERT INTO subjects (code,name,batch_id,faculty_id) VALUES (%s,%s,%s,%s)", (code, sname, bid, f))
        subject_ids.setdefault(bid, []).append(cur.lastrowid)

names = ["Aarav Reddy", "Divya Sharma", "Karthik Naidu", "Lakshmi Prasad", "Manoj Varma", "Neha Patel",
         "Pranav Gupta", "Rohini Das", "Sai Teja", "Tanvi Joshi", "Uday Kiran", "Varsha Menon"]
students = []
for i, n in enumerate(names):
    bid = list(batches.values())[i % 2]
    uid = user(n, f"student{i + 1}@college.edu", "student")
    cur.execute("INSERT INTO students (user_id,roll_no,batch_id) VALUES (%s,%s,%s)", (uid, f"26CS{i + 1:03d}", bid))
    students.append((cur.lastrowid, bid, random.choice([0.62, 0.7, 0.82, 0.9, 0.95, 0.97])))

# Two approved-but-not-yet-registered students, so the registration flow can be tried.
for roll, email in (("26CS101", "new.student1@college.edu"), ("26CS102", "new.student2@college.edu")):
    cur.execute("INSERT INTO roster_entries (roll_no,email,batch_id) VALUES (%s,%s,%s)",
                (roll, email, batches["CSE-AIDS A"]))

days = [date.today() - timedelta(days=d) for d in range(1, 60) if (date.today() - timedelta(days=d)).weekday() < 5][:40]
session_ids = {}
for bid, subs in subject_ids.items():
    for sub in subs:
        for d in days:
            cur.execute("INSERT INTO class_sessions (subject_id,session_date,created_by) VALUES (%s,%s,%s)", (sub, d, fac[0]))
            session_ids[(sub, d)] = cur.lastrowid
att = []
for sid, bid, p in students:
    for sub in subject_ids[bid]:
        for d in days:
            r = random.random()
            att.append((session_ids[(sub, d)], sid, "present" if r < p else "late" if r < p + 0.04 else "absent", fac[0]))
cur.executemany("INSERT INTO attendance (session_id,student_id,status,marked_by) VALUES (%s,%s,%s,%s)", att)

assessment = {}
for bid, subs in subject_ids.items():
    for sub in subs:
        for exam, mx in (("Unit Test 1", 50), ("Mid Term", 100)):
            cur.execute("INSERT INTO assessments (subject_id,exam_name,max_marks) VALUES (%s,%s,%s)", (sub, exam, mx))
            assessment[(sub, exam)] = (cur.lastrowid, mx)
marks = []
for sid, bid, p in students:
    for sub in subject_ids[bid]:
        for exam in ("Unit Test 1", "Mid Term"):
            aid, mx = assessment[(sub, exam)]
            marks.append((aid, sid, round(mx * min(1, max(0.25, random.gauss(0.55 + p / 3, 0.12))), 1)))
cur.executemany("INSERT INTO marks (assessment_id,student_id,marks_obtained) VALUES (%s,%s,%s)", marks)
print("Demo data loaded (synthetic, local use only).\n"
      "Logins:  admin@college.edu / Admin@123   ravi@college.edu / Faculty@123   student1@college.edu / Student@123")
