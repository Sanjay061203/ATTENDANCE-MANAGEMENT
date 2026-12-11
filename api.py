"""JSON API. Every error here is JSON: {"error": {"status": 403, "message": "..."}}.

401 = not signed in, 403 = signed in but not allowed, 404 = no such resource.
(The handlers live in app.py; auth.login_required raises 401/403 for /api/ paths.)
"""
from flask import Blueprint, jsonify, g, abort
from auth import login_required
from db import query
import services as sv
from staff import can_view_student, visible_subject_ids

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/me/attendance")
@login_required("student")
def my_attendance():
    row = query("SELECT id FROM students WHERE user_id = %s", (g.user["id"],), one=True) or abort(404)
    prof = sv.student_profile(row["id"])
    return jsonify(overall=prof["overall"], held=prof["held"], attended=prof["attended"],
                   pending=prof["pending"], subjects=prof["subjects"])


@bp.get("/students/<int:sid>/attendance")
@login_required("admin", "faculty")
def student_attendance(sid):
    if not query("SELECT 1 FROM students WHERE id = %s", (sid,), one=True):
        abort(404)
    if not can_view_student(sid):
        abort(403)
    # Faculty only receive the subjects they teach; admins receive everything.
    prof = sv.student_profile(sid, subject_ids=visible_subject_ids())
    return jsonify(student=prof["student"]["name"], overall=prof["overall"], held=prof["held"],
                   attended=prof["attended"], pending=prof["pending"], avg_marks=prof["avg_marks"],
                   subjects=prof["subjects"], marks=prof["marks"])


@bp.get("/batches")
@login_required("admin", "faculty")
def batches():
    return jsonify(query("SELECT id, name, year FROM batches ORDER BY name"))


@bp.get("/stats")
@login_required("admin", "faculty")
def stats():
    return jsonify(sv.staff_overview(sv.scope_id(g.user)))
