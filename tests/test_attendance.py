import db
import services as sv
from conftest import run, flashes


def counts(app, subject_id):
    with app.app_context():
        return (db.query("SELECT COUNT(*) n FROM class_sessions WHERE subject_id=%s", (subject_id,), one=True)["n"],
                db.query("SELECT COUNT(*) n FROM attendance a JOIN class_sessions c ON c.id=a.session_id "
                         "WHERE c.subject_id=%s", (subject_id,), one=True)["n"])


def test_invalid_date_is_rejected_not_replaced_by_today(app, w):
    f1 = w.client("f1@t.edu")
    for bad in ("2026-02-30", "not-a-date", "2026-13-01", "20261201", ""):
        r = w.register(f1, w.s_py, bad, ["present"] * 3)
        assert r.status_code == 302
        assert any("date isn't valid" in m for m in flashes(f1)), bad
    assert counts(app, w.s_py) == (0, 0)                       # nothing saved, in particular not for today


def test_future_date_is_rejected(app, w):
    f1 = w.client("f1@t.edu")
    from datetime import date, timedelta
    w.register(f1, w.s_py, (date.today() + timedelta(days=1)).isoformat(), ["present"] * 3)
    assert counts(app, w.s_py) == (0, 0)


def test_new_register_starts_unmarked(app, w):
    f1 = w.client("f1@t.edu")
    html = f1.get(f"/attendance?subject_id={w.s_py}&date={w.day(1)}").get_data(as_text=True)
    assert html.count('value="unmarked" checked') == 3
    assert "checked" not in html.replace('value="unmarked" checked', "")   # nobody defaults to Present
    assert "Mark all present" in html and "Clear all" in html and "unmarked" in html


def test_unmarked_student_is_pending_not_hidden(app, w):
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, w.day(1), ["present", "late", "unmarked"])
    assert counts(app, w.s_py) == (1, 2)
    assert any("1 still unmarked" in m for m in flashes(f1))
    with app.app_context():
        p = sv.student_profile(w.students[2])["subjects"]
        py = next(s for s in p if s["code"] == "PY101")
        assert (py["held"], py["attended"], py["pending"], py["pct"]) == (1, 0, 1, 0.0)


def test_three_saved_of_four_held_is_75_percent_everywhere(app, w):
    """The bug in the review: 4 classes held, 3 Present saved must not read 3/3 = 100%."""
    f1 = w.client("f1@t.edu")
    days = ["2020-03-02", "2020-03-03", "2020-03-04", "2020-03-05"]
    for d in days[:3]:
        w.register(f1, w.s_py, d, ["present", "present", "present"])
    w.register(f1, w.s_py, days[3], ["present", "present", "unmarked"])      # student 3 never marked on the 4th
    sid = w.students[2]
    # student profile
    with app.app_context():
        py = next(s for s in sv.student_profile(sid)["subjects"] if s["code"] == "PY101")
        assert (py["held"], py["attended"], py["pending"], py["pct"]) == (4, 3, 1, 75.0)
    # API
    sub = next(s for s in f1.get(f"/api/students/{sid}/attendance").get_json()["subjects"] if s["code"] == "PY101")
    assert (sub["held"], sub["attended"], sub["pending"], sub["pct"]) == (4, 3, 1, 75.0)
    # alerts: 75.0 is shown with 1 pending, using the same figure
    with app.app_context():
        alert_rows = sv.low_attendance(w.f1, 80)
    assert [(r["roll_no"], r["pct"], r["pending"]) for r in alert_rows] == [("T003", 75.0, 1)]
    # dashboard figure for the subject: 11 attended of 12 held
    stats = f1.get("/api/stats").get_json()
    py_stat = next(x for x in stats["per_subject"] if x["code"] == "PY101")
    assert py_stat["pct"] == 91.7 and py_stat["label"] == "PY101 · Batch A" and py_stat["pending"] == 1
    # CSV for the month: the student's row and the totals row
    csv_text = f1.get(f"/reports?month=2020-03&subject_id={w.s_py}&format=csv").get_data(as_text=True).splitlines()
    assert "T003,Student 3,Batch A,Python Programming,4,3,0,0,1,75.0" in csv_text
    assert "TOTAL,,,,12,11,0,0,1,91.7" in csv_text
    # the on-screen report shows the same row and totals
    page = f1.get(f"/reports?month=2020-03&subject_id={w.s_py}").get_data(as_text=True)
    assert "75.0%" in page and "91.7%" in page
    # a month with no classes has no rows and an empty total, not 100%
    empty = f1.get(f"/reports?month=2020-04&subject_id={w.s_py}&format=csv").get_data(as_text=True).splitlines()
    assert empty[-1].startswith("TOTAL,,,,0,0,0,0,0,")


def test_csv_follows_selected_month_and_subject(app, w):
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, "2020-03-02", ["present", "absent", "late"])
    w.register(f1, w.s_py, "2020-04-01", ["absent", "absent", "absent"])
    march = f1.get(f"/reports?month=2020-03&subject_id={w.s_py}&format=csv").get_data(as_text=True).splitlines()
    assert len(march) == 1 + 3 + 1                                   # header + 3 students + total
    assert "T001,Student 1,Batch A,Python Programming,1,1,0,0,0,100.0" in march
    assert "TOTAL,,,,3,1,1,1,0,66.7" in march
    april = f1.get(f"/reports?month=2020-04&format=csv").get_data(as_text=True).splitlines()
    assert "TOTAL,,,,3,0,0,3,0,0.0" in april
    # faculty 1 never sees faculty 2's subject in an "all subjects" export
    assert f1.get(f"/reports?month=2020-03&format=csv").get_data(as_text=True).count("Data Structures") == 0


def test_late_counts_as_attended(app, w):
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, w.day(1), ["late", "absent", "present"])
    with app.app_context():
        r = {x["roll_no"]: x for x in sv.attendance_rows(subject_id=w.s_py)}
    assert r["T001"]["attended"] == 1 and r["T001"]["pct"] == 100.0
    assert r["T002"]["attended"] == 0 and r["T002"]["pct"] == 0.0


def test_rounding_is_half_up_everywhere():
    assert sv.pct(1, 16) == 6.3          # 6.25 rounds up (banker's rounding would give 6.2)
    assert sv.pct(2, 3) == 66.7 and sv.pct(1, 3) == 33.3 and sv.pct(0, 5) == 0.0
    assert sv.pct(3, 0) is None


def test_duplicate_save_changes_nothing(app, w):
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, w.day(1), ["present", "late", "absent"])
    before = run(app, "SELECT student_id, status, marked_by FROM attendance ORDER BY student_id")
    for _ in range(3):
        w.register(f1, w.s_py, w.day(1), ["present", "late", "absent"])
    assert counts(app, w.s_py) == (1, 3)
    assert run(app, "SELECT student_id, status, marked_by FROM attendance ORDER BY student_id") == before


def test_editing_a_saved_entry_and_clearing_it(app, w):
    f1 = w.client("f1@t.edu")
    w.register(f1, w.s_py, w.day(1), ["present", "present", "present"])
    w.register(f1, w.s_py, w.day(1), ["absent", "present", "unmarked"])
    rows = {r["roll_no"]: r["status"] for r in run(
        app, "SELECT st.roll_no, a.status FROM attendance a JOIN students st ON st.id=a.student_id")}
    assert rows == {"T001": "absent", "T002": "present"}
    assert counts(app, w.s_py) == (1, 2)


def test_missing_or_invalid_status_is_flagged_and_nothing_is_saved(app, w):
    f1 = w.client("f1@t.edu")
    r = w.register(f1, w.s_py, w.day(1), {w.students[0]: "present", w.students[1]: "excused"})
    assert r.status_code == 400
    text = r.get_data(as_text=True)
    assert "T002 has an invalid status" in text and "T003 has no status" in text
    assert counts(app, w.s_py) == (0, 0)


def test_cannot_save_a_register_with_nobody_marked(app, w):
    f1 = w.client("f1@t.edu")
    r = w.register(f1, w.s_py, w.day(1), ["unmarked"] * 3)
    assert r.status_code == 400 and counts(app, w.s_py) == (0, 0)


def test_inactive_students_are_excluded_when_loading_and_saving(app, w):
    admin = w.client("admin@t.edu")
    uid = run(app, "SELECT user_id FROM students WHERE id=%s", (w.students[2],))[0]["user_id"]
    admin.post(f"/admin/users/{uid}/toggle")
    f1 = w.client("f1@t.edu")
    html = f1.get(f"/attendance?subject_id={w.s_py}&date={w.day(1)}").get_data(as_text=True)
    assert "T003" not in html and "T001" in html
    r = w.register(f1, w.s_py, w.day(1), ["present", "present", "present"])    # still posts the inactive id
    assert r.status_code == 400 and counts(app, w.s_py) == (0, 0)
    r = w.register(f1, w.s_py, w.day(1), {w.students[0]: "present", w.students[1]: "present"})
    assert r.status_code == 302 and counts(app, w.s_py) == (1, 2)
    with app.app_context():
        assert all(x["roll_no"] != "T003" for x in sv.attendance_rows(subject_id=w.s_py))


def test_faculty_cannot_take_another_teachers_register(app, w):
    f1 = w.client("f1@t.edu")
    assert w.register(f1, w.s_ds, w.day(1), ["present"] * 3).status_code == 403
    assert f1.get(f"/attendance?subject_id={w.s_ds}").status_code == 403
    assert counts(app, w.s_ds) == (0, 0)
