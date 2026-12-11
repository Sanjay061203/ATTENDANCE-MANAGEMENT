"""Queries and business rules.

ATTENDANCE RULES (one place, used by the dashboard, alerts, API, student profile and CSV):
  * Classes held  = saved class sessions for the subject (see class_sessions).
  * Attended      = Present + Late.   Late counts as attended (ATTENDED_STATUSES).
  * Pending       = classes held - entries marked. A student with no entry for a held
                    class is Pending; they are shown, never hidden.
  * Percentage    = attended / classes held, rounded half-up to one decimal by pct().
                    Pending classes are in the denominator, so marking them can only
                    move the figure to what it really is.
"""
import os
import smtplib
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from email.message import EmailMessage

from flask import current_app

import db
from db import query

ATTENDED_STATUSES = ("present", "late")


def pct(part, total):
    """The only rounding rule in the app: half-up to one decimal. None if total is 0."""
    if not total or Decimal(str(total)) == 0:
        return None
    value = Decimal(str(part)) * 100 / Decimal(str(total))
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def mean_pct(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return float((sum(Decimal(str(v)) for v in values) / len(values))
                 .quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def scope_id(user):
    """Faculty only see their own subjects; admins see everything (None = no filter)."""
    return None if user["role"] == "admin" else user["id"]


def faculty_subject_ids(user_id):
    return [r["id"] for r in query("SELECT id FROM subjects WHERE faculty_id = %s", (user_id,))]


def month_bounds(month):
    year, mon = map(int, month.split("-"))
    start = date(year, mon, 1)
    end = date(year + (mon == 12), (mon % 12) + 1, 1)
    return start, end


# ---------------------------------------------------------------- attendance

def attendance_rows(*, faculty_id=None, subject_id=None, student_id=None, subject_ids=None,
                    start=None, end=None, include_archived=False):
    """One row per (active student, subject): classes held, present/late/absent, pending, pct.

    Everything that shows attendance builds on this function so the numbers always agree.
    start/end (end exclusive) limit the classes counted, e.g. to one month.
    """
    on_args, where, args = [], ["1=1"], []
    on_sql = ""
    if start:
        on_sql += " AND cs.session_date >= %s"
        on_args.append(start)
    if end:
        on_sql += " AND cs.session_date < %s"
        on_args.append(end)
    if student_id is not None:           # a profile can be opened for any one student
        where.append("st.id = %s")
        args.append(student_id)
    else:                                # lists and totals count active students only
        where.append("u.active = 1")
    if faculty_id is not None:
        where.append("sub.faculty_id = %s")
        args.append(faculty_id)
    if subject_id is not None:
        where.append("sub.id = %s")
        args.append(subject_id)
    if subject_ids is not None:
        if not subject_ids:
            return []
        where.append("sub.id IN (%s)" % ",".join(["%s"] * len(subject_ids)))
        args.extend(subject_ids)
    if not include_archived:
        where.append("sub.archived = 0")
    rows = query(
        f"""SELECT st.id AS student_id, st.roll_no, u.name, u.email, b.name AS batch,
                   sub.id AS subject_id, sub.code, sub.name AS subject, sub.archived,
                   COUNT(DISTINCT cs.id) AS held,
                   COALESCE(SUM(a.status = 'present'), 0) AS present,
                   COALESCE(SUM(a.status = 'late'), 0) AS late,
                   COALESCE(SUM(a.status = 'absent'), 0) AS absent
            FROM students st
            JOIN users u ON u.id = st.user_id
            JOIN batches b ON b.id = st.batch_id
            JOIN subjects sub ON sub.batch_id = st.batch_id
            LEFT JOIN class_sessions cs ON cs.subject_id = sub.id{on_sql}
            LEFT JOIN attendance a ON a.session_id = cs.id AND a.student_id = st.id
            WHERE {' AND '.join(where)}
            GROUP BY st.id, st.roll_no, u.name, u.email, b.name,
                     sub.id, sub.code, sub.name, sub.archived
            ORDER BY sub.code, b.name, st.roll_no""", on_args + args)
    for r in rows:
        for k in ("held", "present", "late", "absent"):
            r[k] = int(r[k])
        r["attended"] = r["present"] + r["late"]
        r["marked"] = r["attended"] + r["absent"]
        r["pending"] = r["held"] - r["marked"]
        r["pct"] = pct(r["attended"], r["held"])
    return rows


def totals(rows):
    """Sum a list of attendance rows with the same rules as one student's row."""
    t = {k: sum(r[k] for r in rows) for k in ("held", "present", "late", "absent", "attended", "pending")}
    t["pct"] = pct(t["attended"], t["held"])
    return t


def student_profile(sid, subject_ids=None):
    """Attendance + marks for one student.

    subject_ids limits what is shown. Faculty pass their own subject ids, so they never
    see another teacher's subjects (None = everything, for admins and the student).
    """
    st = query(
        """SELECT st.id, st.roll_no, st.batch_id, u.name, u.email, b.name AS batch
           FROM students st JOIN users u ON u.id = st.user_id
           JOIN batches b ON b.id = st.batch_id WHERE st.id = %s""", (sid,), one=True)
    if not st:
        return None
    rows = attendance_rows(student_id=sid, subject_ids=subject_ids, include_archived=True)
    subjects = [{"id": r["subject_id"], "code": r["code"], "name": r["subject"], "archived": bool(r["archived"]),
                 "held": r["held"], "attended": r["attended"], "present": r["present"], "late": r["late"],
                 "absent": r["absent"], "pending": r["pending"], "pct": r["pct"]} for r in rows]
    mark_sql = """SELECT sub.id AS subject_id, sub.code, sub.name AS subject, a.exam_name, a.max_marks,
                         m.marks_obtained
                  FROM assessments a JOIN subjects sub ON sub.id = a.subject_id
                  LEFT JOIN marks m ON m.assessment_id = a.id AND m.student_id = %s
                  WHERE sub.batch_id = %s"""
    margs = [sid, st["batch_id"]]
    if subject_ids is not None:
        if subject_ids:
            mark_sql += " AND sub.id IN (%s)" % ",".join(["%s"] * len(subject_ids))
            margs.extend(subject_ids)
        else:
            mark_sql += " AND 1=0"
    marks = query(mark_sql + " ORDER BY sub.code, a.exam_name", margs)
    for m in marks:
        m["max_marks"] = float(m["max_marks"])
        m["entered"] = m["marks_obtained"] is not None      # blank is not zero
        m["marks_obtained"] = float(m["marks_obtained"]) if m["entered"] else None
        m["pct"] = pct(m["marks_obtained"], m["max_marks"]) if m["entered"] else None
    t = totals(rows)
    return {"student": st, "subjects": subjects, "marks": marks, "overall": t["pct"],
            "held": t["held"], "attended": t["attended"], "pending": t["pending"],
            "avg_marks": mean_pct(m["pct"] for m in marks),
            "marks_entered": sum(1 for m in marks if m["entered"])}


def recent_attendance(sid, limit=10):
    return query(
        """SELECT cs.session_date AS att_date, a.status, sub.name AS subject
           FROM attendance a JOIN class_sessions cs ON cs.id = a.session_id
           JOIN subjects sub ON sub.id = cs.subject_id
           WHERE a.student_id = %s ORDER BY cs.session_date DESC, a.id DESC LIMIT %s""", (sid, limit))


def low_attendance(fid, threshold):
    """Student-subject pairs below the threshold, using the same rounded percentage that is displayed."""
    rows = [r for r in attendance_rows(faculty_id=fid) if r["pct"] is not None and r["pct"] < threshold]
    return sorted(rows, key=lambda r: (r["pct"], r["roll_no"]))


def staff_overview(fid):
    rows = attendance_rows(faculty_id=fid)
    by_subject = {}
    for r in rows:
        by_subject.setdefault(r["subject_id"], []).append(r)
    per_subject = []
    for subject_rows in by_subject.values():
        t = totals(subject_rows)
        first = subject_rows[0]
        if t["held"]:
            per_subject.append({"code": first["code"], "batch": first["batch"],
                                "label": f"{first['code']} · {first['batch']}",
                                "pct": t["pct"], "pending": t["pending"]})
    per_subject.sort(key=lambda x: x["label"])

    scope_sql, scope_args = ("", ()) if fid is None else ("AND sub.faculty_id = %s", (fid,))
    months = [r["ym"] for r in query(
        f"""SELECT DISTINCT DATE_FORMAT(cs.session_date, '%%Y-%%m') AS ym
            FROM class_sessions cs JOIN subjects sub ON sub.id = cs.subject_id
            WHERE sub.archived = 0 {scope_sql} ORDER BY ym DESC LIMIT 6""", scope_args)][::-1]
    trend = []
    for ym in months:
        s, e = month_bounds(ym)
        t = totals(attendance_rows(faculty_id=fid, start=s, end=e))
        trend.append({"label": s.strftime("%b %Y"), "ym": ym, "pct": t["pct"]})

    today = date.today()
    today_t = totals(attendance_rows(faculty_id=fid, start=today, end=today + timedelta(days=1)))

    mark_rows = query(
        f"""SELECT sub.id AS subject_id, sub.code, b.name AS batch, a.max_marks, m.marks_obtained
            FROM marks m JOIN assessments a ON a.id = m.assessment_id
            JOIN subjects sub ON sub.id = a.subject_id JOIN batches b ON b.id = sub.batch_id
            JOIN students st ON st.id = m.student_id JOIN users u ON u.id = st.user_id AND u.active = 1
            WHERE sub.archived = 0 {scope_sql}""", scope_args)
    grouped = {}
    for m in mark_rows:
        g = grouped.setdefault(m["subject_id"], {"code": m["code"], "batch": m["batch"], "vals": []})
        g["vals"].append(pct(m["marks_obtained"], m["max_marks"]))
    marks = sorted(({"code": g["code"], "batch": g["batch"], "label": f"{g['code']} · {g['batch']}",
                     "pct": mean_pct(g["vals"])} for g in grouped.values()), key=lambda x: x["label"])

    if fid is None:
        students = query("SELECT COUNT(*) AS n FROM students st JOIN users u ON u.id = st.user_id "
                         "WHERE u.active = 1", one=True)["n"]
    else:
        students = query(
            """SELECT COUNT(*) AS n FROM students st JOIN users u ON u.id = st.user_id AND u.active = 1
               WHERE st.batch_id IN (SELECT batch_id FROM subjects WHERE faculty_id = %s AND archived = 0)""",
            (fid,), one=True)["n"]
    subjects = query(f"SELECT COUNT(*) AS n FROM subjects sub WHERE sub.archived = 0 {scope_sql}",
                     scope_args, one=True)["n"]
    return {"students": students, "subjects": subjects, "today": today_t["pct"],
            "per_subject": per_subject, "trend": trend, "marks": marks}


def monthly_report(fid, month, subject_id=None):
    start, end = month_bounds(month)
    rows = attendance_rows(faculty_id=fid, subject_id=subject_id, start=start, end=end, include_archived=True)
    return [r for r in rows if r["held"]]


CSV_HEADER = ["Roll no", "Student", "Batch", "Subject", "Classes held", "Present", "Late", "Absent",
              "Pending", "Attendance %"]


def report_csv_rows(rows):
    """The exact rows the CSV contains, including the totals line shown under the on-screen table."""
    out = [CSV_HEADER]
    for r in rows:
        out.append([r["roll_no"], r["name"], r["batch"], r["subject"], r["held"], r["present"], r["late"],
                    r["absent"], r["pending"], "" if r["pct"] is None else r["pct"]])
    t = totals(rows)
    out.append(["TOTAL", "", "", "", t["held"], t["present"], t["late"], t["absent"], t["pending"],
                "" if t["pct"] is None else t["pct"]])
    return out


# --------------------------------------------------------------------- email

def mail_configured():
    return bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USER"))


def send_email(msg):
    with smtplib.SMTP(os.getenv("SMTP_HOST"), int(os.getenv("SMTP_PORT", "587")), timeout=15) as s:
        s.starttls()
        s.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
        s.send_message(msg)


def _claim_alert(student_id, subject_id, day, user_id):
    """True if this caller now owns sending the alert. Safe against retries and double clicks."""
    with db.atomic() as cur:
        cur.execute("INSERT IGNORE INTO alert_log (student_id, subject_id, alert_date, status, sent_by) "
                    "VALUES (%s,%s,%s,'pending',%s)", (student_id, subject_id, day, user_id))
        if cur.rowcount == 1:
            return True
        # Retry only what failed, or a claim that was abandoned more than 10 minutes ago.
        cur.execute("UPDATE alert_log SET status='pending', sent_by=%s, updated_at=NOW() "
                    "WHERE student_id=%s AND subject_id=%s AND alert_date=%s "
                    "AND (status='failed' OR (status='pending' AND updated_at < NOW() - INTERVAL 10 MINUTE))",
                    (user_id, student_id, subject_id, day))
        return cur.rowcount == 1


def _finish_alert(items, day, status):
    with db.atomic() as cur:
        for i in items:
            cur.execute("UPDATE alert_log SET status=%s WHERE student_id=%s AND subject_id=%s AND alert_date=%s",
                        (status, i["student_id"], i["subject_id"], day))


def email_alerts(rows, threshold, sent_by=None, day=None):
    """Email each low-attendance student once per subject per day. Returns a result dict."""
    result = {"sent": 0, "failed": 0, "already_sent": 0, "students": 0, "message": ""}
    if not mail_configured():
        result["message"] = "Email isn't set up yet. Add the SMTP settings to .env to send alerts."
        return result
    day = day or date.today()
    by_student = {}
    for r in rows:
        by_student.setdefault(r["student_id"], {"name": r["name"], "email": r["email"], "items": []})["items"].append(r)
    result["students"] = len(by_student)
    for d in by_student.values():
        mine = [i for i in d["items"] if _claim_alert(i["student_id"], i["subject_id"], day, sent_by)]
        if not mine:
            result["already_sent"] += 1
            continue
        lines = "\n".join(f"- {i['subject']}: {i['pct']}% ({i['attended']} of {i['held']} classes)" for i in mine)
        msg = EmailMessage()
        msg["From"] = os.getenv("MAIL_FROM") or os.getenv("SMTP_USER")
        msg["To"] = d["email"]
        msg["Subject"] = "Attendance alert: below the required minimum"
        msg.set_content(f"Hi {d['name']},\n\nYour attendance is below {threshold}% in:\n{lines}\n\n"
                        "Please speak to your faculty mentor.")
        try:
            send_email(msg)
        except Exception:
            current_app.logger.exception("Alert email failed for student %s", mine[0]["student_id"])
            _finish_alert(mine, day, "failed")
            result["failed"] += 1
        else:
            _finish_alert(mine, day, "sent")
            result["sent"] += 1
    parts = [f"Sent {result['sent']}", f"{result['failed']} failed"]
    if result["already_sent"]:
        parts.append(f"{result['already_sent']} skipped (already emailed today)")
    result["message"] = ", ".join(parts) + ". Running this again only retries the failed ones."
    return result


# ------------------------------------------------------------ mentor summary

def summary_facts(prof, threshold):
    """Figures for the mentor summary. Deliberately contains no name, roll number, email or batch."""
    subs = [s for s in prof["subjects"] if s["held"]]
    facts = [f"Overall attendance: {prof['overall']}% (minimum {threshold}%)",
             f"Average marks: {prof['avg_marks']}%"]
    facts += [f"Attendance {s['code']} {s['name']}: {s['pct']}% ({s['attended']}/{s['held']} classes, "
              f"{s['pending']} not yet marked)" for s in subs]
    facts += [f"Marks {m['code']} {m['exam_name']}: {m['marks_obtained']:g}/{m['max_marks']:g}"
              for m in prof["marks"] if m["entered"]]
    return facts


def performance_summary(prof, threshold):
    """AI summary for mentor review. Falls back to a rule-based summary without an API key."""
    subs = [s for s in prof["subjects"] if s["held"]]
    marks = [m for m in prof["marks"] if m["entered"]]
    key = os.getenv("ANTHROPIC_API_KEY")
    if key:
        try:
            import anthropic
            reply = anthropic.Anthropic(api_key=key).messages.create(
                model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"), max_tokens=400,
                messages=[{"role": "user", "content":
                           "Write a 100-word summary of this student's academic standing for a mentor. "
                           "Use only the data below, invent nothing, and end with two concrete suggestions.\n\n"
                           + "\n".join(summary_facts(prof, threshold))}])
            return reply.content[0].text.strip(), "AI-generated from recorded data"
        except Exception:
            current_app.logger.exception("AI summary failed; using rule-based summary")
    parts = []
    if prof["overall"] is None:
        parts.append("No classes have been held yet.")
    else:
        status = "meets" if prof["overall"] >= threshold else "is below"
        parts.append(f"Overall attendance is {prof['overall']}%, which {status} the {threshold}% minimum.")
        weakest = min(subs, key=lambda s: s["pct"])
        parts.append(f"The weakest subject for attendance is {weakest['name']} at {weakest['pct']}%.")
        if prof["pending"]:
            parts.append(f"{prof['pending']} class entries are still unmarked.")
    if marks:
        best = max(marks, key=lambda m: m["pct"])
        worst = min(marks, key=lambda m: m["pct"])
        parts.append(f"Average marks are {prof['avg_marks']}%; the strongest result is {best['subject']} "
                     f"({best['exam_name']}, {best['pct']}%) and the weakest is {worst['subject']} "
                     f"({worst['exam_name']}, {worst['pct']}%).")
    return " ".join(parts), "Rule-based summary (add ANTHROPIC_API_KEY for AI)"
