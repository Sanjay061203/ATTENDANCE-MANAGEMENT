import pytest
import services as sv
from conftest import run
from test_marks import post_marks


@pytest.fixture()
def filled(app, w):
    """Both subjects of Batch A have a class and an assessment, taught by different faculty."""
    f1, f2 = w.client("f1@t.edu"), w.client("f2@t.edu")
    w.register(f1, w.s_py, "2020-03-02", ["present", "absent", "present"])
    w.register(f2, w.s_ds, "2020-03-02", ["absent", "absent", "present"])
    post_marks(f1, w, "PyQuiz", ["40", "41", "42"], subject=w.s_py)
    post_marks(f2, w, "DsQuiz", ["10", "11", "12"], subject=w.s_ds)
    return w


def test_faculty_sees_only_their_subjects_on_the_profile(app, filled):
    w = filled
    page = w.client("f1@t.edu").get(f"/students/{w.students[0]}").get_data(as_text=True)
    assert "Python Programming" in page and "PyQuiz" in page
    assert "Data Structures" not in page and "DsQuiz" not in page
    assert "Showing only the subjects you teach" in page
    page2 = w.client("f2@t.edu").get(f"/students/{w.students[0]}").get_data(as_text=True)
    assert "Data Structures" in page2 and "Python Programming" not in page2


def test_faculty_overall_figures_cover_only_their_subjects(app, filled):
    w = filled
    sid = w.students[0]
    f1_api = w.client("f1@t.edu").get(f"/api/students/{sid}/attendance").get_json()
    assert [s["code"] for s in f1_api["subjects"]] == ["PY101"]
    assert [m["exam_name"] for m in f1_api["marks"]] == ["PyQuiz"]
    assert f1_api["overall"] == 100.0 and f1_api["avg_marks"] == 80.0       # 40/50, only the Python subject
    admin_api = w.client("admin@t.edu").get(f"/api/students/{sid}/attendance").get_json()
    assert sorted(s["code"] for s in admin_api["subjects"]) == ["DS102", "PY101"]
    assert admin_api["overall"] == 50.0                                      # 1 of 2 classes across both


def test_mentor_summary_is_limited_to_the_faculty_subjects(app, filled):
    w = filled
    page = w.client("f1@t.edu").post(f"/students/{w.students[0]}").get_data(as_text=True)
    assert "Data Structures" not in page


def test_faculty_without_a_subject_in_the_batch_gets_403_on_page_and_api(app, w):
    run(app, "UPDATE subjects SET faculty_id = %s WHERE batch_id = %s", (w.f2, w.batch))
    f1 = w.client("f1@t.edu")
    assert f1.get(f"/students/{w.students[0]}").status_code == 403
    r = f1.get(f"/api/students/{w.students[0]}/attendance")
    assert r.status_code == 403 and r.get_json()["error"]["status"] == 403


def test_students_list_only_lists_faculty_batches(app, w):
    f1 = w.client("f1@t.edu")
    page = f1.get("/students").get_data(as_text=True)
    assert "T001" in page and "T900" not in page


def test_student_sees_everything_about_themselves(app, filled):
    w = filled
    page = w.client("s1@t.edu").get("/me").get_data(as_text=True)
    assert "Python Programming" in page and "Data Structures" in page
    api = w.client("s1@t.edu").get("/api/me/attendance").get_json()
    assert sorted(s["code"] for s in api["subjects"]) == ["DS102", "PY101"]


def test_student_cannot_use_staff_pages_or_other_students(app, filled):
    w = filled
    s1 = w.client("s1@t.edu")
    assert s1.get("/dashboard").status_code == 403
    assert s1.get(f"/students/{w.students[1]}").status_code == 403
    assert s1.get(f"/api/students/{w.students[1]}/attendance").status_code == 403


# ---- API errors are JSON ------------------------------------------------------------------

def test_api_errors_are_json_with_the_right_status(app, w):
    anon = app.test_client()
    for url in ("/api/stats", "/api/batches", "/api/me/attendance", f"/api/students/{w.students[0]}/attendance"):
        r = anon.get(url)
        assert r.status_code == 401 and r.is_json, url
        assert r.get_json() == {"error": {"status": 401, "message": "Sign in to use the API."}}
    f1 = w.client("f1@t.edu")
    r = f1.get("/api/me/attendance")                       # staff on a student-only endpoint
    assert r.status_code == 403 and r.get_json()["error"]["status"] == 403
    r = f1.get("/api/students/99999/attendance")
    assert r.status_code == 404 and r.get_json()["error"]["message"]
    r = f1.get("/api/nope")
    assert r.status_code == 404 and r.is_json
    assert f1.post("/api/stats").status_code == 405 and f1.post("/api/stats").is_json


def test_page_errors_stay_html(app, w):
    anon = app.test_client()
    r = anon.get("/dashboard")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    r = w.client("s1@t.edu").get("/dashboard")
    assert r.status_code == 403 and "text/html" in r.content_type
