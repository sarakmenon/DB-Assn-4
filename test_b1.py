"""Run B1 checks in a fresh, randomly named MySQL database."""
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import bcrypt
from werkzeug.datastructures import MultiDict

from app import create_app
from db import connect
from setup_staff import initialize_staff

ROOT = Path(__file__).resolve().parent


def query(sql, params=()):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(sql, params)
        if cursor.with_rows:
            return cursor.fetchall()
        connection.commit()


def run_sql(path, transform=lambda sql: sql):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(transform(path.read_text(encoding="utf-8")))
        for _, result in cursor.fetchsets():
            list(result)


def run_generator(initial_load=False):
    # Part A asks for confirmation even when the new test database has zero loans.
    subprocess.run(
        [sys.executable, "-u", str(ROOT / "generate_data.py")],
        cwd=ROOT, input="REBUILD LOANS\n" if initial_load else "", text=True, check=True,
    )


def test_registration_and_login():
    app = create_app()
    app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
    client = app.test_client()

    def post(path, data):
        form = MultiDict(data)
        form.add("csrf_token", client.get_cookie("pinecrest_csrf").value)
        return client.post(path, data=form)

    def login(role, password):
        return post("/login", {"email": email, "role": role, "password": password})

    email = "staff0@example.com"
    patron_password = secrets.token_urlsafe(24)
    staff_password = secrets.token_urlsafe(24)
    form = MultiDict([
        ("first_name", "Test"), ("last_name", "Patron"),
        ("email", f" {email.upper()} "),
        ("street", "10 Test Street"),
        ("zip", query("SELECT Zip FROM ZIP_INFO ORDER BY Zip LIMIT 1")[0][0]),
        ("membership", query("SELECT Membership_Type FROM MEMBERSHIP_RULES LIMIT 1")[0][0]),
        ("phone", "555-0101"), ("phone", "555-0102"),
        ("password", patron_password), ("confirm_password", patron_password),
    ])
    assert client.get("/").location == "/login"
    assert client.get("/patron/dashboard").location == "/login"
    assert client.get("/staff/dashboard").location == "/login"
    assert client.get("/register").status_code == 200
    assert client.post("/register", data=form).status_code == 400
    for key in ("membership", "zip"):
        invalid = form.copy()
        invalid[key] = "invalid"
        assert post("/register", invalid).status_code == 400
    assert query("SELECT Card_Number FROM PATRON WHERE Email = %s", (email,)) == []

    # Force the second phone insertion to fail inside the registration transaction.
    query("""
        CREATE TRIGGER test_phone_failure BEFORE INSERT ON PATRON_PHONE
        FOR EACH ROW BEGIN
            IF NEW.Phone = '555-0102' THEN
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Test phone failure';
            END IF;
        END
    """)
    assert post("/register", form).status_code == 503
    assert query("SELECT Card_Number FROM PATRON WHERE Email = %s", (email,)) == []
    query("DROP TRIGGER test_phone_failure")

    assert post("/register", form).location == "/login?registered=1"
    assert post("/register", form).status_code == 409
    patron, stored_hash = query(
        "SELECT Card_Number, Password_Hash FROM PATRON WHERE Email = %s", (email,)
    )[0]
    assert stored_hash.startswith("$2b$")
    assert bcrypt.checkpw(patron_password.encode(), stored_hash.encode())
    assert query("SELECT Phone FROM PATRON_PHONE WHERE Card_Number = %s ORDER BY Phone", (patron,)) == [
        ("555-0101",), ("555-0102",),
    ]

    assert login("staff", staff_password).status_code == 401
    assert login("patron", staff_password).status_code == 401
    assert login("patron", patron_password).location == "/patron/dashboard"
    with client.session_transaction() as session:
        assert dict(session) == {"user_id": patron, "role": "patron"}
    assert b"Test Patron" in client.get("/patron/dashboard").data
    assert client.get("/staff/dashboard").status_code == 403
    assert post("/logout", {}).location == "/login"
    assert client.get("/patron/dashboard").location == "/login"

    assert initialize_staff(email, staff_password)
    assert not initialize_staff(email, patron_password)
    assert login("staff", patron_password).status_code == 401
    assert login("staff", staff_password).location == "/staff/dashboard"
    assert b"Staff dashboard" in client.get("/staff/dashboard").data
    assert client.get("/patron/dashboard").status_code == 403
    assert post("/logout", {}).location == "/login"
    print("Registration, bcrypt, role collision, staff setup, and access checks passed.", flush=True)
    return email


def part_a_counts():
    # Names are supplied by MySQL metadata for the test database.
    tables = query("SHOW TABLES")
    return {table: query(f"SELECT COUNT(*) FROM `{table}`")[0][0] for (table,) in tables}


def main():
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    test_db = f"pinecrest_b1_test_{uuid4().hex}"
    os.environ["DB_NAME"] = "information_schema"
    query(f"CREATE DATABASE `{test_db}`")
    os.environ["DB_NAME"] = test_db
    try:
        print(f"Using isolated MySQL database {test_db}", flush=True)
        # Build the legacy schema to exercise the migration on pre-existing rows.
        run_sql(ROOT / "schema.sql", lambda sql: re.sub(
            r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "",
            sql.replace(",\n    Password_Hash VARCHAR(255) DEFAULT NULL", ""),
        ))
        run_generator(initial_load=True)
        counts = part_a_counts()
        patron_before = query("SELECT * FROM PATRON WHERE Email = 'patron1@example.com'")[0]
        staff_before = query("SELECT * FROM STAFF WHERE Email = 'staff0@example.com'")[0]
        migration = ROOT / "migrations" / "add_authentication.sql"
        run_sql(migration)
        run_sql(migration)
        assert part_a_counts() == counts
        assert query("SELECT * FROM PATRON WHERE Email = 'patron1@example.com'")[0] == (*patron_before, None)
        assert query("SELECT * FROM STAFF WHERE Email = 'staff0@example.com'")[0] == (*staff_before, None)
        print("Migration is repeatable and preserved Part A table counts and sampled account rows.", flush=True)
        email = test_registration_and_login()

        # Also give one generated patron credentials so the rerun hits a real upsert collision.
        generated_hash = bcrypt.hashpw(secrets.token_bytes(24), bcrypt.gensalt()).decode()
        query("UPDATE PATRON SET Password_Hash = %s WHERE Email = 'patron1@example.com'",
              (generated_hash,))
        patron_before = query("SELECT * FROM PATRON WHERE Email IN (%s, %s) ORDER BY Email",
                              (email, "patron1@example.com"))
        staff_before = query("SELECT * FROM STAFF WHERE Email = %s", (email,))
        counts = part_a_counts()
        run_generator()
        assert query("SELECT * FROM PATRON WHERE Email IN (%s, %s) ORDER BY Email",
                     (email, "patron1@example.com")) == patron_before
        assert query("SELECT * FROM STAFF WHERE Email = %s", (email,)) == staff_before
        assert part_a_counts() == counts
        print("Generator rerun preserved accounts, hashes, and table counts.", flush=True)
    finally:
        os.environ["DB_NAME"] = "information_schema"
        query(f"DROP DATABASE `{test_db}`")


if __name__ == "__main__":
    main()

