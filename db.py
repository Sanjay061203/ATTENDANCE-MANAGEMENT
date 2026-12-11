from contextlib import contextmanager

import pymysql
import pymysql.cursors
from flask import g, current_app
from werkzeug.security import generate_password_hash


def get_db():
    if "db" not in g:
        c = current_app.config
        g.db = pymysql.connect(
            host=c["DB_HOST"], port=c["DB_PORT"], user=c["DB_USER"],
            password=c["DB_PASSWORD"], database=c["DB_NAME"], charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor, autocommit=False,
        )
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def query(sql, args=(), one=False):
    with get_db().cursor() as cur:
        cur.execute(sql, args)
        rows = cur.fetchall()
    return (rows[0] if rows else None) if one else list(rows)


def execute(sql, args=()):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            last = cur.lastrowid
        conn.commit()
        return last
    except Exception:
        conn.rollback()
        raise


def transaction(statements):
    """Run many (sql, args) pairs atomically: all succeed or none are saved."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            for sql, args in statements:
                cur.execute(sql, args)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


@contextmanager
def atomic():
    """Yield one cursor; everything done with it commits together or not at all."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise


class RosterClaimError(Exception):
    """The roster entry was claimed by someone else while this signup was running."""


def create_user(name, email, password, role, roll_no=None, batch_id=None, roster_id=None):
    """Create a user (and the student row for students) in one transaction.

    roster_id: the approved roster entry a self-registering student is claiming.
    Admin-created students claim a matching unclaimed roster entry, if there is one.
    """
    with atomic() as cur:
        cur.execute(
            "INSERT INTO users (name,email,password_hash,role) VALUES (%s,%s,%s,%s)",
            (name, email.lower(), generate_password_hash(password), role),
        )
        uid = cur.lastrowid
        if role == "student":
            cur.execute(
                "INSERT INTO students (user_id,roll_no,batch_id) VALUES (%s,%s,%s)",
                (uid, roll_no, batch_id),
            )
            if roster_id is not None:
                cur.execute("UPDATE roster_entries SET claimed_user_id = %s "
                            "WHERE id = %s AND claimed_user_id IS NULL", (uid, roster_id))
                if cur.rowcount != 1:
                    raise RosterClaimError()
            else:
                cur.execute("UPDATE roster_entries SET claimed_user_id = %s "
                            "WHERE roll_no = %s AND claimed_user_id IS NULL", (uid, roll_no))
        return uid
