"""Runs the full three-role demo in a real browser and saves the README screenshots.

    python docs/capture_demo.py            # needs the app running and an EMPTY database with only the first admin

It signs in as admin, faculty and student with the synthetic accounts below, performs every step
of the README walkthrough, then checks one student's totals three ways (register, screen, CSV).
Needs:  pip install playwright && playwright install chromium
"""
import csv
import io
import os
import sys
from datetime import date

from playwright.sync_api import sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:5055")
OUT = os.path.join(os.path.dirname(__file__), "screenshots")
PW = "Demo#Pass123"
ADMIN = (os.getenv("ADMIN_EMAIL", "admin@demo.college.edu"), os.getenv("ADMIN_PASSWORD", "Adm1n#Setup42"))
MONTH = os.getenv("DEMO_MONTH", "2026-12")
CLASSES = [f"{MONTH}-01", f"{MONTH}-02", f"{MONTH}-03"]

# Synthetic people only.
STUDENTS = [("Aarav Reddy", "26CS001"), ("Divya Sharma", "26CS002"),
            ("Karthik Naidu", "26CS003"), ("Lakshmi Prasad", "26CS004")]
email = lambda n: n.split()[0].lower() + "@demo.college.edu"
BATCH = "CSE-AIDS 2026"


def shot(page, name, full=True):
    page.wait_for_load_state("load")
    page.wait_for_timeout(500)          # let CSS transitions settle
    page.screenshot(path=os.path.join(OUT, name), full_page=full)
    print("  saved", name)


def login(page, who, pw):
    page.goto(f"{BASE}/login")
    page.fill("input[name=email]", who)
    page.fill("input[name=password]", pw)
    page.click("button.btn.block")
    page.wait_for_url(lambda u: "/login" not in u)


def logout(page):
    page.click("button.link")
    page.wait_for_url("**/login")


def choose_subject(page, code):
    label = page.locator("select[name=subject_id] option", has_text=code).first.inner_text()
    page.select_option("select[name=subject_id]", label=label)


def set_register(page, subject, day, plan, all_present=False):
    """plan: {roll_no: status}. Statuses not listed stay Unmarked (or Present after 'Mark all present')."""
    page.goto(f"{BASE}/attendance")
    choose_subject(page, subject)
    page.fill("input[name=date]", day)
    page.click("text=Load class")
    page.wait_for_selector(".reg-row")
    if all_present:
        page.click("text=Mark all present")
    for roll, status in plan.items():
        page.locator(".reg-row", has_text=roll).locator(f"label.{status}").click()


def save_register(page):
    page.click("text=Save attendance")
    page.wait_for_selector(".flash")


def main():
    os.makedirs(OUT, exist_ok=True)
    register = {}      # what the faculty member actually recorded: (roll_no, day) -> status
    with sync_playwright() as p:
        browser = p.chromium.launch()

        def new_page():
            ctx = browser.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=True)
            ctx.route("**/fonts.g*apis.com/**", lambda r: r.abort())
            page = ctx.new_page()
            page.on("dialog", lambda d: d.accept())      # "N students still unmarked. Save anyway?"
            return page

        # ------------------------------------------------------------------ 1. admin
        print("1. Admin")
        a = new_page()
        login(a, *ADMIN)
        a.goto(f"{BASE}/admin/batches")
        a.fill("form.filters input[name=name]", BATCH)
        a.fill("form.filters input[name=year]", "2026")
        a.click("form.filters >> text=Add batch")
        for name, role in (("Dr. Ravi Kumar", "faculty"), ("Prof. Meena Iyer", "faculty")):
            a.goto(f"{BASE}/admin/users")
            a.select_option("#roleSel", role)
            a.fill("form#newuser input[name=name]", name)
            a.fill("form#newuser input[name=email]", email(name.replace("Dr. ", "").replace("Prof. ", "")))
            a.fill("form#newuser input[name=password]", PW)
            a.click("form#newuser >> text=Create account")
        a.goto(f"{BASE}/admin/subjects")
        for code, name, fac in (("PY101", "Python Programming", "Dr. Ravi Kumar"),
                                ("DS102", "Data Structures", "Prof. Meena Iyer")):
            a.fill("form.filters input[name=code]", code)
            a.fill("form.filters input[name=name]", name)
            a.select_option("form.filters select[name=batch_id]", label=BATCH)
            a.select_option("form.filters select[name=faculty_id]", label=fac)
            a.click("form.filters >> text=Add subject")
        shot(a, "01-admin-subjects-faculty.png")
        a.goto(f"{BASE}/admin/roster")
        a.select_option("select[name=batch_id]", label=BATCH)
        a.fill("textarea[name=entries]", "\n".join(f"{roll}, {email(n)}" for n, roll in STUDENTS))
        a.click("text=Approve these students")
        shot(a, "02-admin-approved-roll-numbers.png")

        # students self-register against the approved list
        for n, roll in STUDENTS:
            s = new_page()
            s.goto(f"{BASE}/register")
            s.fill("input[name=name]", n)
            s.fill("input[name=email]", email(n))
            s.fill("input[name=roll_no]", roll)
            s.fill("input[name=password]", PW)
            s.click("button.btn.block")
            s.wait_for_url("**/login")
            s.context.close()

        # ------------------------------------------------------------------ 2. faculty
        print("2. Faculty")
        f = new_page()
        login(f, email("Ravi Kumar"), PW)
        # new register: everyone starts Unmarked
        f.goto(f"{BASE}/attendance")
        choose_subject(f, "PY101")
        f.fill("input[name=date]", CLASSES[0])
        f.click("text=Load class")
        shot(f, "03-register-starts-unmarked.png", full=True)

        # class 1: everyone present except Divya
        set_register(f, "PY101", CLASSES[0], {"26CS002": "absent"}, all_present=True)
        save_register(f)
        for _, roll in STUDENTS:
            register[(roll, CLASSES[0])] = "absent" if roll == "26CS002" else "present"
        # class 2: Karthik absent (edited later), Aarav late
        set_register(f, "PY101", CLASSES[1], {"26CS003": "absent", "26CS001": "late"}, all_present=True)
        save_register(f)
        for _, roll in STUDENTS:
            register[(roll, CLASSES[1])] = {"26CS003": "absent", "26CS001": "late"}.get(roll, "present")
        # class 3: Karthik left Unmarked on purpose -> shows the pending warning
        set_register(f, "PY101", CLASSES[2], {"26CS003": "unmarked"}, all_present=True)
        shot(f, "04-unmarked-warning-before-save.png", full=True)
        save_register(f)
        for _, roll in STUDENTS:
            register[(roll, CLASSES[2])] = "unmarked" if roll == "26CS003" else "present"
        shot(f, "05-register-saved-with-pending.png", full=True)

        # edit a saved entry: class 2, Karthik absent -> late
        f.goto(f"{BASE}/attendance")
        choose_subject(f, "PY101")
        f.fill("input[name=date]", CLASSES[1])
        f.click("text=Load class")
        f.locator(".reg-row", has_text="26CS003").locator("label.late").click()
        save_register(f)
        register[("26CS003", CLASSES[1])] = "late"
        shot(f, "06-edited-saved-entry.png", full=True)

        # marks: Unit Test 1 out of 50 (zero, decimal, blank and an over-maximum score)
        f.goto(f"{BASE}/marks")
        choose_subject(f, "PY101")
        f.fill("input[name=exam]", "Unit Test 1")
        f.fill("input[name=max_marks]", "50")
        f.click("form.filters >> text=Load")
        for roll, val in (("26CS001", "42"), ("26CS002", "0"), ("26CS003", "38.5"), ("26CS004", "55")):
            f.locator("tr", has_text=roll).locator("input.mark-in").fill(val)
        f.click("text=Save marks")
        f.wait_for_selector(".flash.error")
        shot(f, "07-marks-skipped-roll-numbers.png", full=True)
        f.locator("tr", has_text="26CS004").locator("input.mark-in").fill("47")
        f.click("text=Save marks")
        f.wait_for_selector(".flash.ok")
        marks = {"26CS001": 42, "26CS002": 0, "26CS003": 38.5, "26CS004": 47}

        # a second faculty member teaches the other subject
        m = new_page()
        login(m, email("Meena Iyer"), PW)
        set_register(m, "DS102", CLASSES[0], {}, all_present=True)
        save_register(m)

        # ------------------------------------------------------------------ 3. student
        print("3. Student")
        st = new_page()
        login(st, email("Karthik Naidu"), PW)
        shot(st, "08-student-sees-updated-attendance-and-marks.png")
        student_html = st.content()

        # ------------------------------------------------------------------ 4. export + match
        print("4. Monthly CSV")
        f.goto(f"{BASE}/reports?month={MONTH}")
        choose_subject(f, "PY101")
        f.click("text=Show report")
        shot(f, "09-monthly-report.png", full=True)
        py_id = f.locator("select[name=subject_id]").input_value()
        csv_text = f.request.get(f"{BASE}/reports?month={MONTH}&subject_id={py_id}&format=csv").text()
        rows = list(csv.reader(io.StringIO(csv_text)))
        header, body = rows[0], rows[1:]
        by_roll = {r[0]: dict(zip(header, r)) for r in body[:-1]}
        k = by_roll["26CS003"]

        mine = [v for (roll, _), v in register.items() if roll == "26CS003"]
        exp = {"held": len(mine), "present": mine.count("present"), "late": mine.count("late"),
               "absent": mine.count("absent"), "pending": mine.count("unmarked")}
        exp["pct"] = round(100 * (exp["present"] + exp["late"]) / exp["held"] + 1e-9, 1)
        csv_vals = {"held": int(k["Classes held"]), "present": int(k["Present"]), "late": int(k["Late"]),
                    "absent": int(k["Absent"]), "pending": int(k["Pending"]), "pct": float(k["Attendance %"])}
        screen_row = f.locator("tbody tr", has_text="26CS003").inner_text().split("\t")
        screen = {"held": int(screen_row[3]), "present": int(screen_row[4]), "late": int(screen_row[5]),
                  "absent": int(screen_row[6]), "pending": int(screen_row[7].replace("–", "0")),
                  "pct": float(screen_row[8].replace("%", ""))}
        student_ok = (f"{exp['present'] + exp['late']}/{exp['held']} classes" in student_html
                      and f"{exp['pending']} pending" in student_html and f"{exp['pct']}%" in student_html)
        print("\n  Karthik Naidu (26CS003), PY101, " + MONTH)
        print("  {:<10}{:>9}{:>9}{:>9}".format("", "register", "screen", "CSV"))
        for key in ("held", "present", "late", "absent", "pending", "pct"):
            print("  {:<10}{:>9}{:>9}{:>9}".format(key, exp[key], screen[key], csv_vals[key]))
        assert exp == screen == csv_vals, "register, screen and CSV disagree"
        assert student_ok, "student page doesn't show the same totals"
        for _, roll in STUDENTS:      # every student's CSV row must match what was recorded in the register
            mine = [v for (r_, _), v in register.items() if r_ == roll]
            got = by_roll[roll]
            assert (int(got["Classes held"]), int(got["Present"]), int(got["Late"]), int(got["Absent"]),
                    int(got["Pending"])) == (len(mine), mine.count("present"), mine.count("late"),
                                             mine.count("absent"), mine.count("unmarked")), f"{roll} differs from the register"
        print("  all four students' CSV rows match the register")
        assert rows[-1][0] == "TOTAL"
        total_held = sum(int(r[4]) for r in body[:-1])
        assert int(rows[-1][4]) == total_held, "CSV totals row doesn't add up"
        print(f"  student page matches; CSV totals row = {rows[-1][4:]}  OK")
        assert marks["26CS003"] == 38.5

        # ------------------------------------------------------------------ 5. faculty visibility + dashboard
        f.goto(f"{BASE}/students")
        f.locator("tr", has_text="26CS003").locator("text=View profile").click()
        profile = f.content()
        assert "Python Programming" in profile and "Data Structures" not in profile
        shot(f, "10-faculty-sees-only-own-subject.png")
        a.goto(f"{BASE}/dashboard")
        a.wait_for_timeout(1200)
        shot(a, "11-admin-dashboard.png")
        browser.close()
    print("\nDemo complete. Screenshots in", OUT)


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        sys.exit(f"DEMO CHECK FAILED: {e}")
