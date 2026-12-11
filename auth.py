import re
from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, g, abort
from werkzeug.security import check_password_hash
from pymysql.err import IntegrityError
from db import query, create_user, RosterClaimError

bp = Blueprint("auth", __name__)
HOME = {"admin": "staff.dashboard", "faculty": "staff.dashboard", "student": "student.dashboard"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def login_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not g.user:
                if request.path.startswith("/api/"):
                    abort(401)          # JSON error, see app.py
                flash("Sign in to continue.", "warn")
                return redirect(url_for("auth.login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


@bp.before_app_request
def load_user():
    uid = session.get("uid")
    g.user = query("SELECT id, name, email, role FROM users WHERE id = %s AND active = 1",
                   (uid,), one=True) if uid else None


def validate_signup(f, role, need_batch=True):
    errors = []
    if len(f.get("name", "").strip()) < 2:
        errors.append("Enter the full name.")
    if not EMAIL_RE.match(f.get("email", "").strip()):
        errors.append("Enter a valid email address.")
    pw = f.get("password", "")
    if len(pw) < 8 or not re.search(r"\d", pw) or not re.search(r"[A-Za-z]", pw):
        errors.append("Use a password with 8+ characters, including letters and a number.")
    if role == "student":
        if not f.get("roll_no", "").strip():
            errors.append("Enter the roll number.")
        if need_batch and (not f.get("batch_id", "").isdigit() or not query(
                "SELECT id FROM batches WHERE id = %s", (f["batch_id"],), one=True)):
            errors.append("Choose a batch.")
    return errors


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for(HOME[g.user["role"]]))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = query("SELECT * FROM users WHERE email = %s AND active = 1", (email,), one=True)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["uid"] = user["id"]
            return redirect(url_for(HOME[user["role"]]))
        flash("That email and password don't match. Check them and try again.", "error")
    return render_template("login.html")


NOT_ON_ROSTER = ("We couldn't match that roll number and email to the approved class list. "
                 "Check them, or ask your admin to add you.")


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Students can only register if an admin has approved their roll number and email.

    The batch always comes from the approved roster entry, never from the form.
    """
    if request.method == "POST":
        f = request.form
        errors = validate_signup(f, "student", need_batch=False)
        if not errors:
            entry = query("""SELECT id, roll_no, batch_id FROM roster_entries
                             WHERE roll_no = %s AND email = %s AND claimed_user_id IS NULL""",
                          (f["roll_no"].strip(), f["email"].strip().lower()), one=True)
            if not entry:
                errors.append(NOT_ON_ROSTER)
            else:
                try:
                    create_user(f["name"].strip(), f["email"].strip(), f["password"], "student",
                                entry["roll_no"], entry["batch_id"], roster_id=entry["id"])
                    flash("Account created. Sign in to see your attendance.", "ok")
                    return redirect(url_for("auth.login"))
                except (IntegrityError, RosterClaimError):
                    errors.append("That email or roll number is already registered.")
        for e in errors:
            flash(e, "error")
    return render_template("register.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
