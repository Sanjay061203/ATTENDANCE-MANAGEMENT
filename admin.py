import re

from flask import Blueprint, render_template, request, redirect, url_for, flash, g, abort
from pymysql.err import IntegrityError
from auth import login_required, validate_signup
from db import query, execute, create_user
from auth import EMAIL_RE

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/batches", methods=["GET", "POST"])
@login_required("admin")
def batches():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("Enter a batch name.", "error")
        else:
            try:
                execute("INSERT INTO batches (name, year) VALUES (%s, %s)",
                        (name, request.form.get("year", type=int)))
                flash(f"Batch {name} added.", "ok")
            except IntegrityError:
                flash("A batch with that name already exists.", "error")
        return redirect(url_for("admin.batches"))
    rows = query("""SELECT b.id, b.name, b.year,
                    (SELECT COUNT(*) FROM students WHERE batch_id = b.id) AS students,
                    (SELECT COUNT(*) FROM subjects WHERE batch_id = b.id) AS subjects
                    FROM batches b ORDER BY b.name""")
    return render_template("admin/batches.html", rows=rows)


@bp.post("/batches/<int:bid>/edit")
@login_required("admin")
def batch_edit(bid):
    name = request.form.get("name", "").strip()
    try:
        if not name:
            raise ValueError
        execute("UPDATE batches SET name = %s, year = %s WHERE id = %s",
                (name, request.form.get("year", type=int), bid))
        flash("Batch updated.", "ok")
    except (ValueError, IntegrityError):
        flash("Couldn't save: use a unique, non-empty batch name.", "error")
    return redirect(url_for("admin.batches"))


@bp.post("/batches/<int:bid>/delete")
@login_required("admin")
def batch_delete(bid):
    try:
        execute("DELETE FROM batches WHERE id = %s", (bid,))
        flash("Batch deleted.", "ok")
    except IntegrityError:
        flash("This batch still has students, subjects or approved roll numbers. Move or remove them first.", "error")
    return redirect(url_for("admin.batches"))


def faculty_problem(faculty_id):
    """None if faculty_id is empty (unassigned) or an active faculty account; else a message."""
    if faculty_id is None:
        return None
    row = query("SELECT role, active FROM users WHERE id = %s", (faculty_id,), one=True)
    if not row or row["role"] != "faculty" or not row["active"]:
        return "Choose an active faculty account."
    return None


@bp.route("/subjects", methods=["GET", "POST"])
@login_required("admin")
def subjects():
    if request.method == "POST":
        f = request.form
        code, name = f.get("code", "").strip().upper(), f.get("name", "").strip()
        faculty_id = f.get("faculty_id", type=int)
        if not code or not name or not f.get("batch_id", "").isdigit():
            flash("Enter a code, a name and a batch.", "error")
        elif not query("SELECT 1 FROM batches WHERE id = %s", (int(f["batch_id"]),), one=True):
            flash("That batch doesn't exist.", "error")
        elif faculty_problem(faculty_id):
            flash(faculty_problem(faculty_id), "error")
        else:
            try:
                execute("INSERT INTO subjects (code, name, batch_id, faculty_id) VALUES (%s,%s,%s,%s)",
                        (code, name, int(f["batch_id"]), faculty_id))
                flash(f"Subject {code} added.", "ok")
            except IntegrityError:
                flash("That subject code already exists for this batch.", "error")
        return redirect(url_for("admin.subjects"))
    rows = query("""SELECT s.id, s.code, s.name, s.faculty_id, s.archived, b.name AS batch FROM subjects s
                    JOIN batches b ON b.id = s.batch_id ORDER BY s.archived, b.name, s.code""")
    return render_template("admin/subjects.html", rows=rows,
                           batches=query("SELECT id, name FROM batches ORDER BY name"),
                           faculty=query("SELECT id, name FROM users WHERE role='faculty' AND active=1 ORDER BY name"))


@bp.post("/subjects/<int:sid>/assign")
@login_required("admin")
def subject_assign(sid):
    faculty_id = request.form.get("faculty_id", type=int)
    if not query("SELECT 1 FROM subjects WHERE id = %s", (sid,), one=True):
        abort(404)
    if faculty_problem(faculty_id):
        flash(faculty_problem(faculty_id), "error")
    else:
        execute("UPDATE subjects SET faculty_id = %s WHERE id = %s", (faculty_id, sid))
        flash("Faculty assignment saved.", "ok")
    return redirect(url_for("admin.subjects"))


def subject_has_records(sid):
    return bool(query("""SELECT 1 FROM class_sessions WHERE subject_id = %s UNION
                         SELECT 1 FROM assessments WHERE subject_id = %s LIMIT 1""", (sid, sid), one=True))


@bp.post("/subjects/<int:sid>/delete")
@login_required("admin")
def subject_delete(sid):
    """Delete an empty subject; archive one that already has attendance or marks."""
    if not query("SELECT 1 FROM subjects WHERE id = %s", (sid,), one=True):
        abort(404)
    if subject_has_records(sid):
        execute("UPDATE subjects SET archived = 1 WHERE id = %s", (sid,))
        flash("This subject has attendance or marks, so it was archived instead of deleted. "
              "Its history is kept and it is hidden from registers, the dashboard and alerts.", "warn")
    else:
        execute("DELETE FROM subjects WHERE id = %s", (sid,))
        flash("Subject deleted.", "ok")
    return redirect(url_for("admin.subjects"))


@bp.post("/subjects/<int:sid>/restore")
@login_required("admin")
def subject_restore(sid):
    execute("UPDATE subjects SET archived = 0 WHERE id = %s", (sid,))
    flash("Subject restored.", "ok")
    return redirect(url_for("admin.subjects"))


ROSTER_LINE = re.compile(r"^\s*([^,\s]+)\s*[,;\t ]\s*(\S+)\s*$")


@bp.route("/roster", methods=["GET", "POST"])
@login_required("admin")
def roster():
    """The approved class list: only these roll numbers + emails can self-register."""
    if request.method == "POST":
        batch_id = request.form.get("batch_id", type=int)
        if not batch_id or not query("SELECT 1 FROM batches WHERE id = %s", (batch_id,), one=True):
            flash("Choose a batch.", "error")
            return redirect(url_for("admin.roster"))
        added, bad = 0, []
        for line in request.form.get("entries", "").splitlines():
            if not line.strip():
                continue
            m = ROSTER_LINE.match(line)
            if not m or not EMAIL_RE.match(m.group(2)):
                bad.append(line.strip()[:40])
                continue
            try:
                execute("INSERT INTO roster_entries (roll_no, email, batch_id) VALUES (%s,%s,%s)",
                        (m.group(1), m.group(2).lower(), batch_id))
                added += 1
            except IntegrityError:
                bad.append(f"{m.group(1)} (already listed)")
        if added:
            flash(f"Approved {added} roll number{'' if added == 1 else 's'}.", "ok")
        if bad:
            flash("Not added: " + "; ".join(bad), "error")
        return redirect(url_for("admin.roster"))
    rows = query("""SELECT r.id, r.roll_no, r.email, b.name AS batch, r.claimed_user_id FROM roster_entries r
                    JOIN batches b ON b.id = r.batch_id ORDER BY b.name, r.roll_no""")
    return render_template("admin/roster.html", rows=rows,
                           batches=query("SELECT id, name FROM batches ORDER BY name"))


@bp.post("/roster/<int:rid>/delete")
@login_required("admin")
def roster_delete(rid):
    execute("DELETE FROM roster_entries WHERE id = %s AND claimed_user_id IS NULL", (rid,))
    flash("Roll number removed from the approved list.", "ok")
    return redirect(url_for("admin.roster"))


@bp.route("/users", methods=["GET", "POST"])
@login_required("admin")
def users():
    if request.method == "POST":
        f, role = request.form, request.form.get("role", "")
        errors = validate_signup(f, role) if role in ("faculty", "student", "admin") else ["Choose a role."]
        if not errors:
            try:
                create_user(f["name"].strip(), f["email"].strip(), f["password"], role,
                            f.get("roll_no", "").strip(), f.get("batch_id", type=int))
                flash(f"{role.title()} account created.", "ok")
            except IntegrityError:
                errors.append("That email or roll number is already registered.")
        for e in errors:
            flash(e, "error")
        return redirect(url_for("admin.users"))
    role = request.args.get("role", "")
    sql = """SELECT u.id, u.name, u.email, u.role, u.active, st.roll_no, b.name AS batch FROM users u
             LEFT JOIN students st ON st.user_id = u.id LEFT JOIN batches b ON b.id = st.batch_id"""
    rows = query(sql + " WHERE u.role = %s ORDER BY u.name", (role,)) if role in ("admin", "faculty", "student") \
        else query(sql + " ORDER BY u.role, u.name")
    return render_template("admin/users.html", rows=rows, role=role,
                           batches=query("SELECT id, name FROM batches ORDER BY name"))


@bp.post("/users/<int:uid>/toggle")
@login_required("admin")
def user_toggle(uid):
    if uid == g.user["id"]:
        flash("You can't deactivate your own account.", "error")
    else:
        execute("UPDATE users SET active = 1 - active WHERE id = %s", (uid,))
        flash("Account status updated.", "ok")
        covered = query("""SELECT COUNT(*) AS n FROM subjects s JOIN users u ON u.id = s.faculty_id
                           WHERE u.id = %s AND u.active = 0 AND s.archived = 0""", (uid,), one=True)["n"]
        if covered:
            flash(f"This account is off but still assigned to {covered} subject(s). "
                  "Assign someone else on the Subjects page so registers can be taken.", "warn")
    return redirect(request.referrer or url_for("admin.users"))


@bp.post("/users/<int:uid>/delete")
@login_required("admin")
def user_delete(uid):
    """Delete accounts with no academic history; switch off (archive) the rest."""
    if uid == g.user["id"]:
        flash("You can't delete your own account.", "error")
        return redirect(url_for("admin.users"))
    has_history = query("""SELECT 1 FROM students st
                           WHERE st.user_id = %s AND (EXISTS (SELECT 1 FROM attendance WHERE student_id = st.id)
                                                      OR EXISTS (SELECT 1 FROM marks WHERE student_id = st.id))""",
                        (uid,), one=True)
    if has_history:
        execute("UPDATE users SET active = 0 WHERE id = %s", (uid,))
        flash("This student has attendance or marks, so the account was switched off (archived) "
              "instead of deleted. Their history is kept.", "warn")
        return redirect(url_for("admin.users"))
    try:
        execute("DELETE FROM students WHERE user_id = %s", (uid,))
        execute("DELETE FROM users WHERE id = %s", (uid,))
        flash("Account deleted.", "ok")
    except IntegrityError:
        flash("That account is linked to other records and couldn't be deleted. Switch it off instead.", "error")
    return redirect(url_for("admin.users"))
