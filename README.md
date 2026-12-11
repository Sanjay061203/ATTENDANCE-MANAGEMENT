# Roll Call: Attendance & Marks Management

A Flask + MySQL web app for colleges. **Admins** set up batches, subjects and faculty; **faculty** take attendance and enter marks; **students** see their own attendance and results. Charts, monthly CSV export, low-attendance email alerts, and an optional AI mentor summary are included.

* [Quick start (local demo)](#quick-start-local-demo)
* [Rules the app follows](#rules-the-app-follows)
* [Deploying for real](#deploying-for-real)
* [Walkthrough with all three roles](#walkthrough-with-all-three-roles)
* [API](#api)
* [Tests](#tests)
* [Upgrading from v1](#upgrading-from-v1)

## Quick start (local demo)

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set DB_USER / DB_PASSWORD for your local MySQL
python seed.py                # creates the database and loads SYNTHETIC demo data
python app.py                 # http://127.0.0.1:5000
```

Demo logins (local sample data only):

| Role | Email | Password |
|---|---|---|
| Admin | admin@college.edu | Admin@123 |
| Faculty | ravi@college.edu | Faculty@123 |
| Student | student1@college.edu | Student@123 |

`seed.py` refuses to run when `APP_ENV=production`, so these published passwords can never be loaded into a live system by accident. All names and addresses in the demo data are invented.

## Rules the app follows

### How attendance is calculated

One function (`services.attendance_rows`) feeds the dashboard, alerts, student profile, API and CSV, and one function (`services.pct`) does the rounding, so the numbers always agree.

| Term | Meaning |
|---|---|
| **Classes held** | Class sessions saved for that subject (one per subject per date). |
| **Attended** | **Present + Late.** Late counts as attended. |
| **Pending** | Classes held minus entries marked. A student with no entry for a held class is Pending. They are shown, never hidden. |
| **Percentage** | Attended ÷ classes held, rounded **half-up to one decimal** (6.25 → 6.3). Pending classes stay in the denominator. |

Example: four classes held, three Present entries saved → **75.0% with 1 pending**, not 3/3 = 100%. Alerts compare the same rounded figure that is displayed against the threshold (`LOW_ATTENDANCE_THRESHOLD`, default 75).

A new register opens with every student **Unmarked**. "Mark all present" is a separate button, the page counts how many are still unmarked, and saving with unmarked students asks for confirmation. A register needs at least one marked student to create a class.

### Who can see what

* **Admin:** everything.
* **Faculty:** only the subjects they are assigned to. On a student's profile, the mentor summary and the API, faculty see attendance and marks for **their subjects only** (and the overall figures cover only those subjects). They can open a student only if they teach that student's batch; otherwise the page and API return 403.
* **Student:** their own data across all subjects.

### Marks

Each assessment is stored once (`assessments`: subject, exam name, **maximum marks**, which must be above zero). Each score (`marks`) must be between 0 and that maximum with at most two decimals. A **blank box means no mark recorded; 0 is a real score** and is shown as 0 / 0.0%. Entries that can't be saved are skipped and listed by roll number, and the valid ones are saved. A wrong maximum can be corrected on the Marks page as long as no saved score would exceed it.

### History is protected

Students, subjects and batches that have attendance or marks cannot be deleted by a cascade. A subject with history is **archived** (hidden from registers, dashboard and alerts, still visible in student profiles, restorable); a student with history is switched off. Faculty assignments are checked on save: the account must exist, be active and have the faculty role.

### Student registration

Students can only register with a **roll number and email an admin has approved** (Admin → Approved roll numbers). The batch comes from that approved entry, not from the form, and each entry can be claimed once.

### Email alerts and the AI summary

Alerts are logged per student, subject and day (`alert_log`) and claimed before sending, so a retry or double click never emails the same alert twice; after a run the page shows how many were sent, failed and skipped, and re-running retries only the failures. The optional AI summary sends **only academic figures** (percentages, counts, scores): never a name, roll number, email or batch. Without `ANTHROPIC_API_KEY` a rule-based summary is used.

## Deploying for real

With `APP_ENV=production` the app **refuses to start** unless it has a unique `SECRET_KEY` (32+ characters, not a placeholder), a `DB_USER` that is not `root`, and a `DB_PASSWORD`. Session cookies are always `Secure` and `HttpOnly` there, so serve the site over HTTPS (set `TRUST_PROXY=1` behind one trusted reverse proxy).

1. **Create the schema** (as a MySQL administrator): `mysql -u root -p < schema.sql`
2. **Create a dedicated database account:** edit the password in `deploy/create_db_user.sql`, then `mysql -u root -p < deploy/create_db_user.sql`. It can only SELECT, INSERT, UPDATE and DELETE in `attendance_db`.
3. **Set environment variables** in your host's secret settings (not in the repo):
   ```
   APP_ENV=production
   SECRET_KEY=<python -c "import secrets; print(secrets.token_hex(32))">
   DB_HOST=...  DB_USER=attendance_app  DB_PASSWORD=...  DB_NAME=attendance_db
   TRUST_PROXY=1
   ```
4. **Create the first admin** (do **not** run `seed.py`):
   ```bash
   python create_admin.py
   ```
   It asks for a name, email and password (hidden, 8+ characters with a letter and a number) and refuses weak ones. It works once; add more admins with `--another`. For one-off jobs it also reads `ADMIN_NAME`, `ADMIN_EMAIL` and `ADMIN_PASSWORD`.
5. **Run:** `gunicorn app:app`
6. Sign in, add batches, faculty and subjects, then approve your students' roll numbers.

## Walkthrough with all three roles

Every step below was run in a real browser by [`docs/capture_demo.py`](docs/capture_demo.py), which also produced the screenshots. To repeat it: load an empty database with `create_admin.py` (email `admin@demo.college.edu`, password `Adm1n#Setup42`), start the app, then run `python docs/capture_demo.py` (needs `pip install playwright && playwright install chromium`). It stops with an error if the register, the on-screen report and the CSV ever disagree. All people in it are synthetic.

**1. Admin creates a batch and assigns faculty.** Admin → Batches → add `CSE-AIDS 2026`. Users → create two faculty accounts. Subjects → add `PY101` (Dr. Ravi Kumar) and `DS102` (Prof. Meena Iyer).

![Admin subjects and faculty](docs/screenshots/01-admin-subjects-faculty.png)

Admin → Approved roll numbers → approve four students (roll number and email). They then register themselves on `/register` and land in the right batch.

![Approved roll numbers](docs/screenshots/02-admin-approved-roll-numbers.png)

**2. Faculty marks a class.** Attendance → PY101 → pick a date → Load class. A new register starts with everyone **Unmarked**.

![New register starts unmarked](docs/screenshots/03-register-starts-unmarked.png)

Use **Mark all present**, adjust exceptions, and leave Karthik unmarked on purpose for the third class. The page shows *1 student still unmarked* and asks to confirm on save.

![Unmarked warning before saving](docs/screenshots/04-unmarked-warning-before-save.png)

![Register saved with a pending entry](docs/screenshots/05-register-saved-with-pending.png)

**3. Faculty edits a saved entry.** Re-open the 2 December register and change Karthik from Absent to Late. Saving the same register again changes nothing else.

![Edited saved entry](docs/screenshots/06-edited-saved-entry.png)

**4. Faculty enters marks for an assessment out of 50.** Marks → PY101 → `Unit Test 1`, out of 50. Scores 42, **0**, 38.5 and 55 are entered. 55 is above the maximum, so that roll number is listed as skipped while the other three save. Correcting it to 47 and saving again completes the sheet.

![Marks saved, over-maximum entry skipped](docs/screenshots/07-marks-skipped-roll-numbers.png)

**5. Student checks attendance and marks.** Karthik signs in and sees PY101 at 66.7% (2 attended of 3 held, 1 pending), and his 38.5 / 50.

![Student view](docs/screenshots/08-student-sees-updated-attendance-and-marks.png)

**6. Export the monthly CSV and match one student's totals.** Monthly reports → December 2026 → PY101 → Download CSV (the same rows appear on screen, with a totals line).

![Monthly report](docs/screenshots/09-monthly-report.png)

Karthik Naidu (26CS003), PY101, December 2026:

| | Register (what faculty recorded) | On-screen report | CSV |
|---|---|---|---|
| Classes held | 3 | 3 | 3 |
| Present | 1 | 1 | 1 |
| Late | 1 | 1 | 1 |
| Absent | 0 | 0 | 0 |
| Pending | 1 | 1 | 1 |
| Attendance % | 66.7 | 66.7 | 66.7 |

The script also confirms all four students' CSV rows against the register, and that the CSV's totals row (12 held, 8 present, 2 late, 1 absent, 1 pending, 83.3%) adds up.

**Extras shown in the run:** faculty see only their own subject on a student's profile (Karthik also has a `DS102` class from the other teacher, which Dr. Kumar can't see):

![Faculty sees only own subject](docs/screenshots/10-faculty-sees-only-own-subject.png)

and the dashboard labels charts with subject **and batch**, and counts **subject alerts** (one student can appear in several subjects):

![Admin dashboard](docs/screenshots/11-admin-dashboard.png)

## API

JSON endpoints, available once signed in (session cookie). Errors are always JSON in one shape, `{"error": {"status": <code>, "message": "..."}}`: **401** not signed in, **403** signed in but not allowed (wrong role, or faculty who don't teach that student's batch), **404** no such resource.

| Endpoint | Who | Notes |
|---|---|---|
| `GET /api/me/attendance` | student | own attendance, all subjects |
| `GET /api/students/<id>/attendance` | admin, faculty | faculty receive only the subjects they teach |
| `GET /api/batches` | admin, faculty | |
| `GET /api/stats` | admin, faculty | dashboard figures |

Real responses from the demo data (`/api/me/attendance` as Karthik; fields shortened to one subject):

```json
{"overall": 75.0, "held": 4, "attended": 3, "pending": 1,
 "subjects": [{"id": 1, "code": "PY101", "name": "Python Programming", "archived": false,
               "held": 3, "present": 1, "late": 1, "absent": 0, "attended": 2, "pending": 1, "pct": 66.7}]}
```

`GET /api/students/3/attendance` as Dr. Kumar (subjects shortened to the one he teaches). `entered: false` marks a blank score, which is not the same as 0:

```json
{"student": "Karthik Naidu", "overall": 66.7, "held": 3, "attended": 2, "pending": 1, "avg_marks": 77.0,
 "subjects": [{"id": 1, "code": "PY101", "name": "Python Programming", "held": 3, "present": 1, "late": 1,
               "absent": 0, "attended": 2, "pending": 1, "pct": 66.7, "archived": false}],
 "marks": [{"subject_id": 1, "code": "PY101", "subject": "Python Programming", "exam_name": "Unit Test 1",
            "max_marks": 50.0, "marks_obtained": 38.5, "entered": true, "pct": 77.0}]}
```

`GET /api/batches`:

```json
[{"id": 1, "name": "CSE-AIDS 2026", "year": 2026}]
```

`GET /api/stats` (Dr. Kumar):

```json
{"students": 4, "subjects": 1, "today": null,
 "per_subject": [{"code": "PY101", "batch": "CSE-AIDS 2026", "label": "PY101 · CSE-AIDS 2026", "pct": 83.3, "pending": 1}],
 "marks": [{"code": "PY101", "batch": "CSE-AIDS 2026", "label": "PY101 · CSE-AIDS 2026", "pct": 63.8}],
 "trend": [{"label": "Dec 2026", "ym": "2026-12", "pct": 83.3}]}
```

Errors:

```json
401  GET /api/stats (not signed in)           {"error": {"status": 401, "message": "Sign in to use the API."}}
403  GET /api/stats (signed in as a student)  {"error": {"status": 403, "message": "You don't have access to this resource."}}
404  GET /api/students/999/attendance         {"error": {"status": 404, "message": "That resource doesn't exist."}}
```

## Tests

```bash
pip install -r requirements-dev.txt
# needs a MySQL/MariaDB the test user can create databases on (defaults: 127.0.0.1, user rc / password rcpass)
TEST_DB_HOST=127.0.0.1 TEST_DB_USER=... TEST_DB_PASSWORD=... python -m pytest tests -q
```

The suite drops and recreates `attendance_test`, so never point it at real data. It covers, among others: invalid, empty and future dates; a new register starting Unmarked; unmarked students counted as pending; 3-of-4 classes giving 75.0% on the profile, API, alerts, dashboard, report and CSV; Late counting as attended; half-up rounding; duplicate saves; editing and clearing entries; missing or invalid statuses; inactive students; a score of zero versus blank; marks above the maximum and invalid maximums; faculty subject access on the page and the API; JSON API errors; production config checks; secure cookies; roster-checked registration; faculty assignment validation; archiving instead of deleting; retry-safe emails; and the AI prompt containing no student identifiers.

## Upgrading from v1

Back up first (`mysqldump`), then run `migrations/001_v2.sql` against your database. It converts saved dates into class sessions (students with no entry on a held date become Pending, so some percentages may drop to their true value), moves the maximum marks into assessments, and switches deletes from cascading to protected. It ends with queries to check row counts and any assessment whose maximums differed; drop `attendance_v1` and `marks_v1` once you are satisfied.

## Project layout

```
app.py          config, error handlers          services.py   attendance rules, queries, alerts, summary
auth.py         login, roster registration      staff.py      registers, marks, reports, student profiles
admin.py        users, batches, subjects, roster api.py        JSON API
student.py      student dashboard               seed.py       local demo data only
create_admin.py first admin for deployments     schema.sql    database schema
deploy/         dedicated MySQL account         migrations/   v1 to v2 upgrade
tests/          pytest suite                    docs/         demo script and screenshots
```
