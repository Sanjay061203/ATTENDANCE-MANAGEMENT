import db
from conftest import run, flashes


def post_marks(client, w, exam, scores, max_marks="50", subject=None):
    data = {"subject_id": subject or w.s_py, "exam": exam, "max_marks": max_marks}
    data.update({f"mark_{sid}": v for sid, v in zip(w.students, scores)})
    return client.post("/marks", data=data)


def stored(app, exam="Quiz"):
    return {r["roll_no"]: float(r["marks_obtained"]) for r in run(
        app, """SELECT st.roll_no, m.marks_obtained FROM marks m JOIN students st ON st.id = m.student_id
                JOIN assessments a ON a.id = m.assessment_id WHERE a.exam_name = %s""", (exam,))}


def test_assessment_stores_maximum_once(app, w):
    f1 = w.client("f1@t.edu")
    post_marks(f1, w, "Quiz", ["45", "30", "50"])
    a = run(app, "SELECT subject_id, exam_name, max_marks FROM assessments")
    assert len(a) == 1 and (a[0]["exam_name"], float(a[0]["max_marks"])) == ("Quiz", 50.0)
    cols = [c["Field"] for c in run(app, "SHOW COLUMNS FROM marks")]
    assert "max_marks" not in cols and "exam_name" not in cols       # per-student rows carry only the score
    assert stored(app) == {"T001": 45.0, "T002": 30.0, "T003": 50.0}


def test_zero_is_a_real_score_and_blank_is_not(app, w):
    f1 = w.client("f1@t.edu")
    post_marks(f1, w, "Quiz", ["0", "", "20"])
    assert stored(app) == {"T001": 0.0, "T003": 20.0}                # zero kept, blank has no row
    with app.app_context():
        import services as sv
        marks = {m["exam_name"]: m for m in sv.student_profile(w.students[0])["marks"]}
        assert marks["Quiz"]["entered"] and marks["Quiz"]["marks_obtained"] == 0.0 and marks["Quiz"]["pct"] == 0.0
        blank = sv.student_profile(w.students[1])["marks"][0]
        assert not blank["entered"] and blank["pct"] is None
        assert sv.student_profile(w.students[1])["avg_marks"] is None
        assert sv.student_profile(w.students[0])["avg_marks"] == 0.0
    page = f1.get(f"/marks?subject_id={w.s_py}&exam=Quiz").get_data(as_text=True)
    assert 'value="0"' in page                                       # the zero is shown back, not blanked
    api = f1.get(f"/api/students/{w.students[1]}/attendance").get_json()["marks"][0]
    assert api["marks_obtained"] is None and api["entered"] is False


def test_clearing_a_box_removes_the_mark(app, w):
    f1 = w.client("f1@t.edu")
    post_marks(f1, w, "Quiz", ["10", "20", "30"])
    post_marks(f1, w, "Quiz", ["10", "", "30"])
    assert stored(app) == {"T001": 10.0, "T003": 30.0}


def test_marks_above_maximum_are_skipped_with_roll_numbers(app, w):
    f1 = w.client("f1@t.edu")
    post_marks(f1, w, "Quiz", ["51", "50", "abc"])
    msgs = flashes(f1)
    skipped = [m for m in msgs if m.startswith("Skipped")][0]
    assert "T001 (51 is above the maximum 50)" in skipped and "T003" in skipped and "T002" not in skipped
    assert stored(app) == {"T002": 50.0}                              # the valid one is saved; skipped ones are not


def test_other_invalid_scores_are_skipped(app, w):
    f1 = w.client("f1@t.edu")
    post_marks(f1, w, "Quiz", ["-1", "nan", "12.345"])
    assert stored(app) == {}
    skipped = [m for m in flashes(f1) if m.startswith("Skipped")][0]
    assert all(r in skipped for r in ("T001", "T002", "T003"))
    post_marks(f1, w, "Quiz", ["inf", "1e2", "12.5"])
    assert stored(app) == {"T003": 12.5}


def test_maximum_must_be_positive(app, w):
    f1 = w.client("f1@t.edu")
    for bad in ("0", "-5", "abc", "nan", "inf", "10000"):
        post_marks(f1, w, "Bad", ["1", "1", "1"], max_marks=bad)
    assert run(app, "SELECT COUNT(*) n FROM assessments")[0]["n"] == 0
    assert run(app, "SELECT COUNT(*) n FROM marks")[0]["n"] == 0


def test_database_rejects_a_nonpositive_maximum(app, w):
    import pymysql
    with app.app_context():
        try:
            db.execute("INSERT INTO assessments (subject_id, exam_name, max_marks) VALUES (%s,'X',0)", (w.s_py,))
        except pymysql.err.Error:
            return
    raise AssertionError("expected the CHECK constraint to reject max_marks = 0")


def test_existing_assessment_keeps_its_stored_maximum(app, w):
    f1 = w.client("f1@t.edu")
    post_marks(f1, w, "Quiz", ["10", "", ""], max_marks="50")
    post_marks(f1, w, "Quiz", ["10", "60", ""], max_marks="100")      # a forged larger max in the form is ignored
    assert stored(app) == {"T001": 10.0}
    assert float(run(app, "SELECT max_marks FROM assessments")[0]["max_marks"]) == 50.0


def test_maximum_can_be_corrected_but_not_below_saved_scores(app, w):
    f1 = w.client("f1@t.edu")
    post_marks(f1, w, "Quiz", ["40", "", ""], max_marks="50")
    f1.post("/marks/maximum", data={"subject_id": w.s_py, "exam": "Quiz", "new_max": "30"})
    assert float(run(app, "SELECT max_marks FROM assessments")[0]["max_marks"]) == 50.0
    f1.post("/marks/maximum", data={"subject_id": w.s_py, "exam": "Quiz", "new_max": "80"})
    assert float(run(app, "SELECT max_marks FROM assessments")[0]["max_marks"]) == 80.0


def test_faculty_cannot_enter_marks_for_another_subject(app, w):
    f1 = w.client("f1@t.edu")
    assert post_marks(f1, w, "Quiz", ["1", "1", "1"], subject=w.s_ds).status_code == 403
    assert run(app, "SELECT COUNT(*) n FROM assessments")[0]["n"] == 0
