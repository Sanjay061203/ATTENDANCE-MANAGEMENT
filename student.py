from flask import Blueprint, render_template, g, abort, current_app
from auth import login_required
from db import query
import services as sv

bp = Blueprint("student", __name__)


@bp.route("/me")
@login_required("student")
def dashboard():
    row = query("SELECT id FROM students WHERE user_id = %s", (g.user["id"],), one=True)
    if not row:
        abort(404)
    prof = sv.student_profile(row["id"])
    low = [s for s in prof["subjects"] if s["pct"] is not None and s["pct"] < current_app.config["LOW_ATTENDANCE"]]
    return render_template("student/dashboard.html", prof=prof, recent=sv.recent_attendance(row["id"], 8), low=low)
