import subprocess
import sys

import pytest

import services as sv
from conftest import run, flashes, HOST, USER, PASSWORD, NAME

GOOD_KEY = "k" * 40


# ---- configuration --------------------------------------------------------------------------

def test_production_requires_a_unique_secret_and_a_dedicated_db_user(monkeypatch):
    from app import build_config
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DB_USER", "attendance_app")
    monkeypatch.setenv("DB_PASSWORD", "x")
    for bad in ("", "dev-only-change-me", "change-me-to-a-long-random-string", "short"):
        monkeypatch.setenv("SECRET_KEY", bad)
        with pytest.raises(RuntimeError, match="SECRET_KEY"):
            build_config()
    monkeypatch.setenv("SECRET_KEY", GOOD_KEY)
    monkeypatch.setenv("DB_USER", "root")
    with pytest.raises(RuntimeError, match="not root"):
        build_config()
    monkeypatch.setenv("DB_USER", "attendance_app")
    monkeypatch.setenv("DB_PASSWORD", "")
    with pytest.raises(RuntimeError, match="DB_PASSWORD"):
        build_config()


def test_production_turns_on_secure_cookies(monkeypatch):
    from app import build_config
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", GOOD_KEY)
    monkeypatch.setenv("DB_USER", "attendance_app")
    monkeypatch.setenv("DB_PASSWORD", "x")
    cfg = build_config()
    assert cfg["SESSION_COOKIE_SECURE"] is True and cfg["SESSION_COOKIE_HTTPONLY"] is True
    monkeypatch.setenv("APP_ENV", "development")
    assert build_config()["SESSION_COOKIE_SECURE"] is False


def test_secure_cookie_flag_is_sent(app, w):
    app.config["SESSION_COOKIE_SECURE"] = True
    r = app.test_client().post("/login", data={"email": "f1@t.edu", "password": "Passw0rdA"},
                               base_url="https://localhost")
    assert "Secure" in r.headers["Set-Cookie"] and "HttpOnly" in r.headers["Set-Cookie"]


def test_seed_refuses_to_run_in_production(tmp_path):
    env = {"APP_ENV": "production", "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "seed.py"], capture_output=True, text=True, env=env,
                         cwd=str(__import__("pathlib").Path(__file__).parent.parent))
    assert out.returncode != 0 and "won't run when APP_ENV=production" in out.stderr


def test_create_admin_makes_the_first_admin_and_only_once(app, tmp_path):
    root = str(__import__("pathlib").Path(__file__).parent.parent)
    env = {"PATH": "/usr/bin:/bin", "DB_HOST": HOST, "DB_USER": USER, "DB_PASSWORD": PASSWORD, "DB_NAME": NAME,
           "ADMIN_NAME": "First Admin", "ADMIN_EMAIL": "first@school.edu", "ADMIN_PASSWORD": "Str0ngPass1"}
    ok = subprocess.run([sys.executable, "create_admin.py"], capture_output=True, text=True, env=env, cwd=root)
    assert ok.returncode == 0, ok.stderr
    assert run(app, "SELECT role, active FROM users WHERE email='first@school.edu'")[0] == {"role": "admin", "active": 1}
    again = subprocess.run([sys.executable, "create_admin.py"], capture_output=True, text=True, env=env, cwd=root)
    assert again.returncode != 0 and "already exists" in again.stderr
    weak = subprocess.run([sys.executable, "create_admin.py", "--another"], capture_output=True, text=True,
                          env={**env, "ADMIN_EMAIL": "x@school.edu", "ADMIN_PASSWORD": "short"}, cwd=root)
    assert weak.returncode != 0 and run(app, "SELECT COUNT(*) n FROM users WHERE role='admin'")[0]["n"] == 1


# ---- registration ------------------------------------------------------------------------------

def register(client, **kw):
    data = {"name": "New Student", "email": "new@t.edu", "roll_no": "R100", "password": "Passw0rdA"}
    data.update(kw)
    return client.post("/register", data=data)


def test_registration_needs_an_approved_roll_number_and_email(app, w):
    c = app.test_client()
    assert register(c).status_code == 200                                   # nobody approved yet
    assert run(app, "SELECT COUNT(*) n FROM users WHERE email='new@t.edu'")[0]["n"] == 0
    admin = w.client("admin@t.edu")
    admin.post("/admin/roster", data={"batch_id": w.batch, "entries": "R100, new@t.edu\nR101 other@t.edu\nbad line"})
    assert register(c, roll_no="R999").status_code == 200                   # roll number not approved
    assert register(c, email="stranger@t.edu").status_code == 200           # email doesn't match the approved one
    assert run(app, "SELECT COUNT(*) n FROM users WHERE role='student' AND email LIKE '%%stranger%%'")[0]["n"] == 0
    r = register(c)
    assert r.status_code == 302
    row = run(app, "SELECT st.roll_no, st.batch_id FROM students st JOIN users u ON u.id=st.user_id WHERE u.email='new@t.edu'")[0]
    assert (row["roll_no"], row["batch_id"]) == ("R100", w.batch)
    # the form can't pick the batch, and the entry can't be claimed twice
    assert register(c, name="Copy", batch_id=w.batch2).status_code == 200
    assert run(app, "SELECT COUNT(*) n FROM students WHERE roll_no='R100'")[0]["n"] == 1


def test_registration_form_has_no_batch_picker(app, w):
    assert "batch_id" not in app.test_client().get("/register").get_data(as_text=True)


def test_self_registration_cannot_create_staff(app, w):
    app.test_client().post("/register", data={"name": "X Y", "email": "x@t.edu", "roll_no": "R1",
                                              "password": "Passw0rdA", "role": "admin"})
    assert run(app, "SELECT COUNT(*) n FROM users WHERE email='x@t.edu'")[0]["n"] == 0


# ---- admin: faculty assignments and protecting history ------------------------------------------

def test_subject_assignment_requires_an_active_faculty_account(app, w):
    admin = w.client("admin@t.edu")
    student_uid = run(app, "SELECT user_id FROM students WHERE id=%s", (w.students[0],))[0]["user_id"]
    for bad in (student_uid, w.admin, 99999):
        admin.post(f"/admin/subjects/{w.s_py}/assign", data={"faculty_id": bad})
        assert run(app, "SELECT faculty_id FROM subjects WHERE id=%s", (w.s_py,))[0]["faculty_id"] == w.f1
    admin.post(f"/admin/users/{w.f2}/toggle")                                # switch faculty two off
    admin.post(f"/admin/subjects/{w.s_py}/assign", data={"faculty_id": w.f2})
    assert run(app, "SELECT faculty_id FROM subjects WHERE id=%s", (w.s_py,))[0]["faculty_id"] == w.f1
    admin.post(f"/admin/users/{w.f2}/toggle")
    admin.post(f"/admin/subjects/{w.s_py}/assign", data={"faculty_id": w.f2})
    assert run(app, "SELECT faculty_id FROM subjects WHERE id=%s", (w.s_py,))[0]["faculty_id"] == w.f2
    admin.post("/admin/subjects", data={"code": "NEW1", "name": "New", "batch_id": w.batch, "faculty_id": student_uid})
    assert run(app, "SELECT COUNT(*) n FROM subjects WHERE code='NEW1'")[0]["n"] == 0


def test_subject_with_history_is_archived_not_deleted(app, w):
    f1, admin = w.client("f1@t.edu"), w.client("admin@t.edu")
    w.register(f1, w.s_py, "2020-03-02", ["present", "present", "present"])
    admin.post(f"/admin/subjects/{w.s_py}/delete")
    assert run(app, "SELECT archived FROM subjects WHERE id=%s", (w.s_py,))[0]["archived"] == 1
    assert run(app, "SELECT COUNT(*) n FROM attendance")[0]["n"] == 3        # history intact
    assert "Python Programming" not in f1.get("/attendance").get_data(as_text=True)
    assert all(x["code"] != "PY101" for x in f1.get("/api/stats").get_json()["per_subject"])
    sid = w.students[0]
    page = w.client("admin@t.edu").get(f"/students/{sid}").get_data(as_text=True)
    assert "archived" in page                                                # profile still shows the history
    admin.post(f"/admin/subjects/{w.s_py}/restore")
    assert run(app, "SELECT archived FROM subjects WHERE id=%s", (w.s_py,))[0]["archived"] == 0
    admin.post(f"/admin/subjects/{w.s_ds}/delete")                           # nothing recorded: really deleted
    assert run(app, "SELECT COUNT(*) n FROM subjects WHERE id=%s", (w.s_ds,))[0]["n"] == 0


def test_student_with_history_is_archived_not_deleted(app, w):
    f1, admin = w.client("f1@t.edu"), w.client("admin@t.edu")
    w.register(f1, w.s_py, "2020-03-02", ["present", "present", "present"])
    uid = run(app, "SELECT user_id FROM students WHERE id=%s", (w.students[0],))[0]["user_id"]
    admin.post(f"/admin/users/{uid}/delete")
    assert run(app, "SELECT active FROM users WHERE id=%s", (uid,))[0]["active"] == 0
    assert run(app, "SELECT COUNT(*) n FROM attendance WHERE student_id=%s", (w.students[0],))[0]["n"] == 1
    other = w.stu_b_uid                                                       # no records: really deleted
    admin.post(f"/admin/users/{other}/delete")
    assert run(app, "SELECT COUNT(*) n FROM users WHERE id=%s", (other,))[0]["n"] == 0


def test_database_blocks_cascading_deletes_of_history(app, w):
    import pymysql, db
    w.register(w.client("f1@t.edu"), w.s_py, "2020-03-02", ["present", "present", "present"])
    with app.app_context():
        for sql in ("DELETE FROM students WHERE id = %s", ):
            with pytest.raises(pymysql.err.IntegrityError):
                db.execute(sql, (w.students[0],))
        with pytest.raises(pymysql.err.IntegrityError):
            db.execute("DELETE FROM subjects WHERE id = %s", (w.s_py,))
        with pytest.raises(pymysql.err.IntegrityError):
            db.execute("DELETE FROM batches WHERE id = %s", (w.batch,))


# ---- email alerts are safe to retry ---------------------------------------------------------------

@pytest.fixture()
def mailer(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_USER", "u")
    sent, state = [], {"fail": set()}

    def fake(msg):
        if msg["To"] in state["fail"]:
            raise OSError("smtp down")
        sent.append(msg["To"])
    monkeypatch.setattr(sv, "send_email", fake)
    return sent, state


def make_low(app, w):
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, "2020-03-02", ["absent", "absent", "present"])
    return f1


def test_alert_emails_are_not_duplicated_on_retry(app, w, mailer):
    sent, _ = mailer
    f1 = make_low(app, w)
    f1.post("/alerts")
    assert sorted(sent) == ["s1@t.edu", "s2@t.edu"]
    assert "Sent 2, 0 failed" in flashes(f1)[-1]
    f1.post("/alerts")                                  # same action retried (double click, refresh, resubmit)
    assert sorted(sent) == ["s1@t.edu", "s2@t.edu"]
    assert "2 skipped (already emailed today)" in flashes(f1)[-1]
    assert run(app, "SELECT COUNT(*) n FROM alert_log WHERE status='sent'")[0]["n"] == 2


def test_failed_alerts_are_counted_and_only_they_are_retried(app, w, mailer):
    sent, state = mailer
    f1 = make_low(app, w)
    state["fail"] = {"s2@t.edu"}
    f1.post("/alerts")
    assert sent == ["s1@t.edu"] and "Sent 1, 1 failed" in flashes(f1)[-1]
    assert run(app, "SELECT status FROM alert_log ORDER BY student_id")[1]["status"] == "failed"
    state["fail"] = set()
    f1.post("/alerts")
    assert sorted(sent) == ["s1@t.edu", "s2@t.edu"]      # s1 not emailed twice, s2 now delivered
    assert "Sent 1, 0 failed, 1 skipped" in flashes(f1)[-1]


def test_concurrent_claim_lets_only_one_sender_win(app, w):
    with app.app_context():
        from datetime import date
        first = sv._claim_alert(w.students[0], w.s_py, date.today(), w.f1)
        second = sv._claim_alert(w.students[0], w.s_py, date.today(), w.f1)
    assert (first, second) == (True, False)


def test_alert_email_not_configured_message(app, w, monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    f1 = make_low(app, w)
    f1.post("/alerts")
    assert "isn't set up" in flashes(f1)[-1]


# ---- AI summary privacy ----------------------------------------------------------------------------

def test_ai_prompt_contains_no_student_identifiers(app, w, monkeypatch):
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, "2020-03-02", ["present", "absent", "late"])
    sid = w.students[0]
    from test_marks import post_marks
    post_marks(f1, w, "Quiz", ["40", "", ""])
    captured = {}

    class FakeMessages:
        def create(self, **kw):
            captured.update(kw)
            class R:  # minimal response object
                content = [type("T", (), {"text": "Summary text"})()]
            return R()

    class FakeClient:
        def __init__(self, api_key): self.messages = FakeMessages()

    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    page = f1.post(f"/students/{sid}").get_data(as_text=True)
    assert "Summary text" in page and "AI-generated" in page
    prompt = captured["messages"][0]["content"]
    for secret in ("Student 1", "T001", "s1@t.edu", "Batch A"):
        assert secret not in prompt, secret
    assert "Attendance PY101 Python Programming: 100.0%" in prompt and "Marks PY101 Quiz: 40/50" in prompt


def test_summary_falls_back_to_rules_without_a_key(app, w, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, "2020-03-02", ["present", "absent", "late"])
    page = f1.post(f"/students/{w.students[0]}").get_data(as_text=True)
    assert "Rule-based summary" in page and "Overall attendance is 100.0%" in page
