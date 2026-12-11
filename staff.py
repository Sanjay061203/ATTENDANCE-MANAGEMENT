import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import (Blueprint, render_template, request, redirect, url_for, flash,
                   g, abort, Response, current_app)
from pymysql.err import IntegrityError

import db
import services as sv
from auth import login_required
from db import query

bp = Blueprint("staff", __name__)
STAFF = ("admin", "faculty")
STATUSES = ("present", "late", "absent")
STATUS_CHOICES = STATUSES + ("unmarked",)       # "unmarked" clears a saved entry
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_SCORE = Decimal("9999.99")                  # DECIMAL(6,2)


# ------------------------------------------------------------------ helpers

def scope_subjects():
    """Subjects this user can take registers and enter marks for (archived ones are hidden)."""
    sql = """SELECT s.id, s.code, s.name, s.batch_id, b.name AS batch FROM subjects s
             JOIN batches b ON b.id = s.batch_id WHERE s.archived = 0"""
    if g.user["role"] == "admin":
        return query(sql + " ORDER BY b.name, s.code")
    return query(sql + " AND s.faculty_id = %s ORDER BY b.name, s.code", (g.user["id"],))


def pick_subject(subjects):
    """The requested subject if it is one of `subjects`. Raises 403 for any other subject id."""
    sid = request.values.get("subject_id", type=int)
    if sid is None:
        return None
    subject = next((s for s in subjects if s["id"] == sid), None)
    if subject is None:
        abort(403)
    return subject


def active_roster(subject):
    """The students shown in a register or marks sheet. Used both when loading and when saving."""
    return query("""SELECT st.id, st.roll_no, u.name FROM students st
                    JOIN users u ON u.id = st.user_id
                    WHERE st.batch_id = %s AND u.active = 1 ORDER BY st.roll_no""", (subject["batch_id"],))


def can_view_student(sid):
    if g.user["role"] == "admin":
        return True
    return bool(query("""SELECT 1 FROM students st JOIN subjects sub ON sub.batch_id = st.batch_id
                         WHERE st.id = %s AND sub.faculty_id = %s LIMIT 1""", (sid, g.user["id"]), one=True))


def visible_subject_ids():
    """Which subjects' data this user may see on a student profile: None = all (admin)."""
    return None if g.user["role"] == "admin" else sv.faculty_subject_ids(g.user["id"])


def parse_day(raw):
    """Strict YYYY-MM-DD. Returns a date or None; never falls back to today."""
    if not DATE_RE.fullmatch(raw or ""):
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def parse_number(raw, allow_zero):
    """A finite number with at most 2 decimals, within DECIMAL(6,2). Returns Decimal or None."""
    try:
        val = Decimal(raw.strip())
        if not val.is_finite() or val != val.quantize(Decimal("0.01")) or val > MAX_SCORE:
            return None
    except (InvalidOperation, AttributeError):
        return None
    if val < 0 or (val == 0 and not allow_zero):
        return None
    return val


# ---------------------------------------------------------------- dashboard

@bp.route("/dashboard")
@login_required(*STAFF)
def dashboard():
    fid = sv.scope_id(g.user)
    data = sv.staff_overview(fid)
    alerts = sv.low_attendance(fid, current_app.config["LOW_ATTENDANCE"])
    hour = datetime.now().hour
    greeting = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
    return render_template("staff/dashboard.html", data=data, alerts=alerts[:5], alert_count=len(alerts),
                           alert_students=len({a["student_id"] for a in alerts}), greeting=greeting)


# --------------------------------------------------------------- attendance

def register_rows(subject, day, posted=None):
    """Roster with each student's saved status (None = Unmarked). `posted` overlays unsaved choices."""
    rows = query("""SELECT st.id, st.roll_no, u.name, a.status FROM students st
                    JOIN users u ON u.id = st.user_id
                    LEFT JOIN class_sessions cs ON cs.subject_id = %s AND cs.session_date = %s
                    LEFT JOIN attendance a ON a.session_id = cs.id AND a.student_id = st.id
                    WHERE st.batch_id = %s AND u.active = 1 ORDER BY st.roll_no""",
                 (subject["id"], day, subject["batch_id"]))
    if posted is not None:
        for r in rows:
            val = posted.get(f"status_{r['id']}")
            r["status"] = val if val in STATUSES else None
    return rows


@bp.route("/attendance", methods=["GET", "POST"])
@login_required(*STAFF)
def attendance():
    subjects = scope_subjects()
    subject = pick_subject(subjects)
    raw_date = request.values.get("date")
    if request.method == "POST":
        day = parse_day(raw_date)                       # saving needs an explicit, valid date: no fallback
    else:
        day = parse_day(raw_date) if raw_date else date.today()
    roster, held = [], None

    if request.method == "POST":
        if subject is None:
            flash("Choose one of your subjects first.", "error")
            return redirect(url_for("staff.attendance"))
        if day is None:
            flash("That date isn't valid. Use a real date in YYYY-MM-DD form; nothing was saved.", "error")
            return redirect(url_for("staff.attendance", subject_id=subject["id"]))
        if day > date.today():
            flash("You can't mark attendance for a future date.", "error")
            return redirect(url_for("staff.attendance", subject_id=subject["id"], date=day.isoformat()))

        students = active_roster(subject)
        known = {str(s["id"]) for s in students}
        problems = []
        chosen = {}
        for s in students:
            val = request.form.get(f"status_{s['id']}")
            if val is None:
                problems.append(f"{s['roll_no']} has no status")
            elif val not in STATUS_CHOICES:
                problems.append(f"{s['roll_no']} has an invalid status")
            else:
                chosen[s["id"]] = val
        extra = [k for k in request.form if k.startswith("status_") and k[7:] not in known]
        if extra:
            problems.append(f"{len(extra)} entr{'y is' if len(extra) == 1 else 'ies are'} for students "
                            "who aren't in this register")
        marked = {i: v for i, v in chosen.items() if v in STATUSES}
        exists = query("SELECT 1 FROM class_sessions WHERE subject_id = %s AND session_date = %s",
                       (subject["id"], day), one=True)
        if not problems and not marked and not exists:
            problems.append("no student is marked, so there is no class to record")
        if problems:
            flash("Nothing was saved: " + "; ".join(problems) + ".", "error")
            roster = register_rows(subject, day, posted=request.form)
            return render_template("staff/attendance.html", subjects=subjects, subject=subject, day=day,
                                   today=date.today().isoformat(), roster=roster), 400

        with db.atomic() as cur:     # all rows save together or not at all
            cur.execute("""INSERT INTO class_sessions (subject_id, session_date, created_by) VALUES (%s,%s,%s)
                           ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id)""",
                        (subject["id"], day, g.user["id"]))
            session_id = cur.lastrowid
            for sid, status in chosen.items():
                if status == "unmarked":
                    cur.execute("DELETE FROM attendance WHERE session_id = %s AND student_id = %s",
                                (session_id, sid))
                else:       # saving the same register twice changes nothing
                    cur.execute("""INSERT INTO attendance (session_id, student_id, status, marked_by)
                                   VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE
                                   marked_by = IF(status <> VALUES(status), VALUES(marked_by), marked_by),
                                   status = VALUES(status)""", (session_id, sid, status, g.user["id"]))
        unmarked = len(chosen) - len(marked)
        counts = {s: sum(1 for v in marked.values() if v == s) for s in STATUSES}
        msg = (f"Saved {len(marked)} of {len(chosen)} students: {counts['present']} present, "
               f"{counts['late']} late, {counts['absent']} absent.")
        if unmarked:
            msg += f" {unmarked} still unmarked (pending)."
        flash(msg, "warn" if unmarked else "ok")
        return redirect(url_for("staff.attendance", subject_id=subject["id"], date=day.isoformat()))

    if raw_date and day is None:
        flash("That date isn't valid. Pick a real date.", "error")
        day = date.today()
    elif subject:
        roster = register_rows(subject, day)
        held = query("SELECT 1 FROM class_sessions WHERE subject_id = %s AND session_date = %s",
                     (subject["id"], day), one=True) is not None
    return render_template("staff/attendance.html", subjects=subjects, subject=subject, day=day,
                           today=date.today().isoformat(), roster=roster, held=held)


# -------------------------------------------------------------------- marks

def load_assessment(subject, exam):
    return query("SELECT id, max_marks FROM assessments WHERE subject_id = %s AND exam_name = %s",
                 (subject["id"], exam), one=True)


@bp.route("/marks", methods=["GET", "POST"])
@login_required(*STAFF)
def marks():
    subjects = scope_subjects()
    subject = pick_subject(subjects)
    exam = request.values.get("exam", "").strip()[:60]
    exams, roster, assessment, max_marks = [], [], None, None
    if subject:
        exams = [r["exam_name"] for r in query(
            "SELECT exam_name FROM assessments WHERE subject_id = %s ORDER BY exam_name", (subject["id"],))]
        assessment = load_assessment(subject, exam) if exam else None
        if assessment:
            max_marks = assessment["max_marks"]
        elif exam:
            max_marks = parse_number(request.values.get("max_marks", "100"), allow_zero=False)

    if request.method == "POST":
        if not subject or not exam:
            flash("Choose a subject and an assessment name first.", "error")
            return redirect(url_for("staff.marks"))
        if max_marks is None:
            flash("The maximum marks must be a number greater than zero (up to two decimals).", "error")
            return redirect(url_for("staff.marks", subject_id=subject["id"], exam=exam))
        students = active_roster(subject)
        saves, clears, skipped, blanks = [], [], [], 0
        for s in students:
            raw = request.form.get(f"mark_{s['id']}")
            if raw is None:
                continue                                     # not part of the submitted form: leave as is
            if not raw.strip():
                clears.append(s["id"])                       # blank = no mark recorded (not zero)
                blanks += 1
                continue
            val = parse_number(raw, allow_zero=True)
            if val is None:
                skipped.append(f"{s['roll_no']} ({raw.strip()[:12]} isn't a valid score)")
            elif val > max_marks:
                skipped.append(f"{s['roll_no']} ({val:g} is above the maximum {max_marks:g})")
            else:
                saves.append((s["id"], val))
        with db.atomic() as cur:
            cur.execute("INSERT IGNORE INTO assessments (subject_id, exam_name, max_marks) VALUES (%s,%s,%s)",
                        (subject["id"], exam, max_marks))
            cur.execute("SELECT id FROM assessments WHERE subject_id = %s AND exam_name = %s",
                        (subject["id"], exam))
            aid = cur.fetchone()["id"]
            for sid, val in saves:
                cur.execute("""INSERT INTO marks (assessment_id, student_id, marks_obtained) VALUES (%s,%s,%s)
                               ON DUPLICATE KEY UPDATE marks_obtained = VALUES(marks_obtained)""", (aid, sid, val))
            for sid in clears:
                cur.execute("DELETE FROM marks WHERE assessment_id = %s AND student_id = %s", (aid, sid))
        msg = f"Saved {len(saves)} marks for {exam} (out of {max_marks:g})."
        if blanks:
            msg += f" {blanks} left blank (no mark recorded)."
        flash(msg, "ok")
        if skipped:
            flash("Skipped, not saved: " + "; ".join(skipped) + ".", "error")
        return redirect(url_for("staff.marks", subject_id=subject["id"], exam=exam))

    if subject and exam and max_marks is not None:
        roster = query("""SELECT st.id, st.roll_no, u.name, m.marks_obtained FROM students st
                          JOIN users u ON u.id = st.user_id
                          LEFT JOIN assessments a ON a.subject_id = %s AND a.exam_name = %s
                          LEFT JOIN marks m ON m.assessment_id = a.id AND m.student_id = st.id
                          WHERE st.batch_id = %s AND u.active = 1 ORDER BY st.roll_no""",
                       (subject["id"], exam, subject["batch_id"]))
    elif subject and exam:
        flash("Enter the maximum marks as a number greater than zero.", "error")
    return render_template("staff/marks.html", subjects=subjects, subject=subject, exam=exam, exams=exams,
                           max_marks=max_marks if max_marks is not None else Decimal("100"),
                           is_new=bool(exam) and assessment is None, roster=roster)


@bp.post("/marks/maximum")
@login_required(*STAFF)
def marks_maximum():
    """Correct an assessment's maximum, as long as no saved score would end up above it."""
    subject = pick_subject(scope_subjects()) or abort(404)
    exam = request.form.get("exam", "").strip()
    assessment = load_assessment(subject, exam) or abort(404)
    new_max = parse_number(request.form.get("new_max", ""), allow_zero=False)
    top = query("SELECT MAX(marks_obtained) AS top FROM marks WHERE assessment_id = %s",
                (assessment["id"],), one=True)["top"]
    if new_max is None:
        flash("The maximum must be a number greater than zero.", "error")
    elif top is not None and top > new_max:
        flash(f"Can't lower the maximum to {new_max:g}: a saved score is {top:g}. Correct that score first.", "error")
    else:
        db.execute("UPDATE assessments SET max_marks = %s WHERE id = %s", (new_max, assessment["id"]))
        flash(f"Maximum for {exam} is now {new_max:g}.", "ok")
    return redirect(url_for("staff.marks", subject_id=subject["id"], exam=exam))


# ------------------------------------------------------------ alerts/reports

@bp.route("/alerts", methods=["GET", "POST"])
@login_required(*STAFF)
def alerts():
    rows = sv.low_attendance(sv.scope_id(g.user), current_app.config["LOW_ATTENDANCE"])
    if request.method == "POST":
        result = sv.email_alerts(rows, current_app.config["LOW_ATTENDANCE"], sent_by=g.user["id"])
        flash(result["message"], "error" if result["failed"] else "ok" if result["sent"] or result["already_sent"] else "warn")
        return redirect(url_for("staff.alerts"))
    return render_template("staff/alerts.html", rows=rows, mail_ready=sv.mail_configured(),
                           students=len({r["student_id"] for r in rows}))


@bp.route("/reports")
@login_required(*STAFF)
def reports():
    month = request.args.get("month", "")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        if month:
            flash("That month isn't valid, so this month is shown instead.", "warn")
        month = date.today().strftime("%Y-%m")
    subjects = scope_subjects()
    subject = pick_subject(subjects)
    rows = sv.monthly_report(sv.scope_id(g.user), month, subject["id"] if subject else None)
    if request.args.get("format") == "csv":
        out = io.StringIO()
        csv.writer(out).writerows(sv.report_csv_rows(rows))
        name = f"attendance_{month}" + (f"_{subject['code']}" if subject else "")
        return Response(out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename={name}.csv"})
    return render_template("staff/reports.html", rows=rows, totals=sv.totals(rows), month=month,
                           subjects=subjects, subject=subject)


# ----------------------------------------------------------------- students

@bp.route("/students")
@login_required(*STAFF)
def students():
    q = request.args.get("q", "").strip()
    sql = """SELECT st.id, st.roll_no, u.name, u.email, b.name AS batch FROM students st
             JOIN users u ON u.id = st.user_id JOIN batches b ON b.id = st.batch_id
             WHERE (u.name LIKE %s OR st.roll_no LIKE %s)"""
    args = [f"%{q}%", f"%{q}%"]
    if g.user["role"] == "faculty":
        sql += " AND st.batch_id IN (SELECT batch_id FROM subjects WHERE faculty_id = %s)"
        args.append(g.user["id"])
    return render_template("staff/students.html", rows=query(sql + " ORDER BY b.name, st.roll_no", args), q=q)


@bp.route("/students/<int:sid>", methods=["GET", "POST"])
@login_required(*STAFF)
def student_detail(sid):
    if not can_view_student(sid):
        abort(403)
    prof = sv.student_profile(sid, subject_ids=visible_subject_ids()) or abort(404)
    summary = None
    if request.method == "POST":
        summary = sv.performance_summary(prof, current_app.config["LOW_ATTENDANCE"])
    return render_template("staff/student_detail.html", prof=prof, summary=summary,
                           restricted=g.user["role"] == "faculty")
