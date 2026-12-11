"""Create the first admin for a real deployment:  python create_admin.py

Reads the same environment variables as the app (DB_HOST, DB_USER, ...), asks for a name,
email and password (the password is never echoed or stored in a file), and refuses weak
passwords. Run it once, from your host's shell or a one-off job, after loading schema.sql.
Use --another to add a further admin once one already exists.
"""
import getpass
import os
import sys

import pymysql
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

load_dotenv()

from auth import validate_signup   # same name/email/password rules as the web forms


def main():
    conn = pymysql.connect(host=os.getenv("DB_HOST", "localhost"), port=int(os.getenv("DB_PORT", "3306")),
                           user=os.getenv("DB_USER", "root"), password=os.getenv("DB_PASSWORD", ""),
                           database=os.getenv("DB_NAME", "attendance_db"), charset="utf8mb4")
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'")
    if cur.fetchone()[0] and "--another" not in sys.argv:
        sys.exit("An admin already exists. Run with --another to add one more.")
    name = os.getenv("ADMIN_NAME") or input("Admin full name: ").strip()
    email = (os.getenv("ADMIN_EMAIL") or input("Admin email: ")).strip().lower()
    password = os.getenv("ADMIN_PASSWORD") or getpass.getpass("Password (8+ characters, letters and a number): ")
    if not os.getenv("ADMIN_PASSWORD") and password != getpass.getpass("Repeat password: "):
        sys.exit("The passwords don't match. Nothing was created.")
    errors = validate_signup({"name": name, "email": email, "password": password}, "admin")
    if errors:
        sys.exit("Nothing was created:\n  - " + "\n  - ".join(errors))
    try:
        cur.execute("INSERT INTO users (name,email,password_hash,role) VALUES (%s,%s,%s,'admin')",
                    (name, email, generate_password_hash(password)))
    except pymysql.err.IntegrityError:
        sys.exit("That email is already registered.")
    conn.commit()
    cur.execute("SELECT COUNT(*) FROM users WHERE email LIKE '%@college.edu'")
    if cur.fetchone()[0]:
        print("WARNING: demo accounts (@college.edu) exist in this database. Delete them before going live.")
    print(f"Admin {email} created. Sign in, then add faculty on the Users page.")


if __name__ == "__main__":
    main()
