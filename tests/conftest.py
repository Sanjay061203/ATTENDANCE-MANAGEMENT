"""Tests run against a real MySQL/MariaDB database (default: attendance_test) because the
rules under test (unique keys, transactions, aggregates) live partly in SQL.

  TEST_DB_HOST / TEST_DB_USER / TEST_DB_PASSWORD / TEST_DB_NAME override the defaults.
  The database is dropped and recreated at the start of the run: never point it at real data.
"""
import os
import sys
from datetime import date, timedelta

import pymysql
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ.pop("APP_ENV", None)

HOST = os.getenv("TEST_DB_HOST", "127.0.0.1")
USER = os.getenv("TEST_DB_USER", "rc")
PASSWORD = os.getenv("TEST_DB_PASSWORD", "rcpass")
NAME = os.getenv("TEST_DB_NAME", "attendance_test")
SCHEMA = os.path.join(os.path.dirname(os.path.dirname(__file__)), "schema.sql")


@pytest.fixture(scope="session")
def _schema():
    conn = pymysql.connect(host=HOST, user=USER, password=PASSWORD, autocommit=True)
    cur = conn.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS {NAME}")
    for stmt in open(SCHEMA, encoding="utf8").read().split(";"):
        if stmt.strip():
            cur.execute(stmt.replace("attendance_db", NAME))
    conn.close()


@pytest.fixture()
def app(_schema):
    from app import create_app
    flask_app = create_app({"TESTING": True, "WTF_CSRF_ENABLED": False, "DB_HOST": HOST, "DB_USER": USER,
                            "DB_PASSWORD": PASSWORD, "DB_NAME": NAME})
    conn = pymysql.connect(host=HOST, user=USER, password=PASSWORD, database=NAME, autocommit=True)
    cur = conn.cursor()
    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    cur.execute("SHOW TABLES")
    for (t,) in cur.fetchall():
        cur.execute(f"TRUNCATE TABLE `{t}`")
    cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    conn.close()
    return flask_app


def run(app, sql, args=()):
    """Run one statement and return all rows (for setup and for assertions)."""
    import db
    with app.app_context():
        rows = db.query(sql, args)
        if not rows:
            db.execute(sql, args) if not sql.lstrip().upper().startswith("SELECT") else None
        return rows


class World:
    """admin + two faculty + batch A (3 students) with two subjects, one per faculty."""

    def __init__(self, app):
        import db
        self.app = app
        with app.app_context():
            self.admin = db.create_user("Admin One", "admin@t.edu", "Passw0rdA", "admin")
            self.f1 = db.create_user("Faculty One", "f1@t.edu", "Passw0rdA", "faculty")
            self.f2 = db.create_user("Faculty Two", "f2@t.edu", "Passw0rdA", "faculty")
            self.batch = db.execute("INSERT INTO batches (name, year) VALUES ('Batch A', 2026)")
            self.batch2 = db.execute("INSERT INTO batches (name, year) VALUES ('Batch B', 2026)")
            self.s_py = db.execute("INSERT INTO subjects (code,name,batch_id,faculty_id) VALUES "
                                   "('PY101','Python Programming',%s,%s)", (self.batch, self.f1))
            self.s_ds = db.execute("INSERT INTO subjects (code,name,batch_id,faculty_id) VALUES "
                                   "('DS102','Data Structures',%s,%s)", (self.batch, self.f2))
            self.s_b = db.execute("INSERT INTO subjects (code,name,batch_id,faculty_id) VALUES "
                                   "('PY101','Python Programming',%s,%s)", (self.batch2, self.f2))
            self.students = []
            for i in range(1, 4):
                uid = db.create_user(f"Student {i}", f"s{i}@t.edu", "Passw0rdA", "student", f"T00{i}", self.batch)
                self.students.append(db.query("SELECT id FROM students WHERE user_id = %s", (uid,), one=True)["id"])
            self.stu_b_uid = db.create_user("Other Batch", "sb@t.edu", "Passw0rdA", "student", "T900", self.batch2)

    def client(self, email):
        c = self.app.test_client()
        r = c.post("/login", data={"email": email, "password": "Passw0rdA"})
        assert r.status_code == 302, "login failed"
        return c

    def day(self, n):
        return (date.today() - timedelta(days=n)).isoformat()

    def register(self, client, subject_id, day, statuses, **extra):
        """POST a register. statuses: list matching self.students, or a dict id -> status."""
        data = {"subject_id": subject_id, "date": day}
        if isinstance(statuses, dict):
            data.update({f"status_{k}": v for k, v in statuses.items()})
        else:
            data.update({f"status_{sid}": st for sid, st in zip(self.students, statuses)})
        data.update(extra)
        return client.post("/attendance", data=data)


@pytest.fixture()
def w(app):
    return World(app)


def flashes(client):
    """Flash messages waiting in the session, as plain text."""
    with client.session_transaction() as s:
        return [m for _, m in s.get("_flashes", [])]
