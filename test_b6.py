"""B6 loan dashboard and report checks on controlled, disposable MySQL data."""
import argparse
import os
import re
import secrets
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import bcrypt
from flask import template_rendered

from app import create_app
from test_b1 import ROOT, query, run_sql
from test_b2 import seed_catalog

LOAN_INSERT = """
INSERT INTO LOAN
    (Checkout_Date, Due_Date, Return_Date, Fine_Amount, Employee_ID, Card_Number, Catalog_ID, Copy_Number)
VALUES (%s, %s, %s, %s, 1, %s, %s, %s)
"""


def seed_reports():
    seed_catalog()
    today = query("SELECT CURRENT_DATE")[0][0]
    query("UPDATE MATERIAL SET Genre='Fiction' WHERE Catalog_ID=48")
    query("UPDATE MEMBERSHIP_RULES SET Daily_Fine_Rate=0.25 WHERE Membership_Type='Adult'")
    query("INSERT INTO MEMBERSHIP_RULES VALUES ('Short', 2, 7, 0.75), ('Unused', 1, 3, 0.10)")
    query("""
        INSERT INTO PATRON (F_Name, L_Name, Email, Street, Zip, Membership_Type, Join_Date)
        VALUES ('Other', 'Patron', 'other@example.com', '2 Test St', '75001', 'Short', '2000-01-01'),
               ('Empty', 'Patron', 'empty@example.com', '3 Test St', '75001', 'Short', '2000-01-01')
    """)
    query("INSERT INTO PATRON_PHONE VALUES (1,'555-0101'),(1,'555-0102'),(2,'555-0103')")
    for catalog_id in (3, *range(9, 31)):
        query("""
            INSERT INTO COPY (Catalog_ID, Copy_Number, Status, Acquisition_Date, `Condition`, Shelf_ID)
            VALUES (%s, 1, 'Available', '2020-01-01', 'Good', 1)
        """, (catalog_id,))

    def active(card, catalog, days, fine=0):
        query(LOAN_INSERT, (today - timedelta(days=15), today + timedelta(days=days), None, fine, card, catalog, 1))
        query("UPDATE COPY SET Status='Checked Out' WHERE Catalog_ID=%s AND Copy_Number=1", (catalog,))

    active(1, 1, -5, 99)
    active(1, 2, 0)
    active(1, 3, 3)
    active(2, 9, -8)
    for catalog in range(10, 30):
        active(2, catalog, -2)

    checkout = date(2024, 12, 1)
    due = checkout + timedelta(days=7)
    for number in range(21):
        returned = due + timedelta(days=1) if number == 0 else due
        query(LOAN_INSERT, (checkout, due, returned, 4 if number == 0 else 0, 1, 1, 1 + number % 2))
    query(LOAN_INSERT, (checkout, due, due, 0, 2, 1, 2))
    for catalog in range(9, 22):
        for _ in range(3 if catalog == 9 else 2 if catalog == 10 else 1):
            query(LOAN_INSERT, (checkout, due, due, 0, 2, catalog, 1))
    query(LOAN_INSERT, (date(2024, 12, 31), today + timedelta(days=1), None, 0, 2, 12, 1))
    for outside in (date(2024, 11, 30), date(2025, 1, 1)):
        query(LOAN_INSERT, (outside, outside + timedelta(days=7), outside + timedelta(days=1), 0, 2, 10, 1))
    return today


def test_views(today):
    app = create_app()
    app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
    client = app.test_client()

    def login(role, user_id=1):
        with client.session_transaction() as session:
            session.update(role=role, user_id=user_id)

    def get(path, status=200, **params):
        contexts = []

        def capture(sender, template, context, **extra):
            contexts.append(context)

        with template_rendered.connected_to(capture, app):
            response = client.get(path, query_string=params)
        assert response.status_code == status, response.get_data(as_text=True)
        assert response.headers.get("Cache-Control") == "no-store"
        return contexts[0], response.get_data(as_text=True)

    reports = ("/staff/reports", "/staff/reports/overdue",
               "/staff/reports/top-borrowed", "/staff/reports/genre-membership")
    for path in ("/patron/dashboard", *reports):
        assert client.get(path).location == "/login"
    login("patron")
    for path in reports:
        assert client.get(path).status_code == 403

    dashboard, html = get("/patron/dashboard", card_number=2)
    assert [row["Catalog_ID"] for row in dashboard["current"]] == [1, 2, 3]
    assert [row["loan_status"] for row in dashboard["current"]] == ["Overdue", "Due Today", "Active"]
    assert [row["Due_Date"] for row in dashboard["current"]] == [today - timedelta(days=5), today, today + timedelta(days=3)]
    assert [row["accrued_fine"] for row in dashboard["current"]] == [Decimal("1.25"), Decimal("0.00"), Decimal("0.00")]
    assert dashboard["summary"] == {
        "active_count": 3, "overdue_count": 1, "history_count": 21,
        "accrued_total": Decimal("1.25"), "recorded_total": Decimal("4.00"),
        "total_fines": Decimal("5.25"),
    }
    assert dashboard["max_loans"] == 5 and "Other Patron" not in html
    assert all(phrase in html for phrase in ("$5.25", "3 of 5 allowed", "My Reservations", "My Digital Accesses", "Page 1 of 2"))
    assert len(dashboard["history"]) == 20
    second, html = get("/patron/dashboard", page=2)
    assert len(second["history"]) == 1
    assert second["history"][0]["Fine_Amount"] == Decimal("4.00")
    assert second["history"][0]["loan_status"] == "Returned Late"
    assert "Page 2 of 2" in html
    assert dashboard["history"][-1]["Loan_ID"] > second["history"][0]["Loan_ID"]
    assert get("/patron/dashboard", page="bad")[0]["history_paging"]["page"] == 1
    assert get("/patron/dashboard", page="999")[0]["history_paging"]["page"] == 2

    login("patron", 2)
    other, _ = get("/patron/dashboard")
    assert other["current"][0]["accrued_fine"] == Decimal("6.00")
    assert other["summary"]["accrued_total"] == Decimal("36.00")
    login("patron", 3)
    _, html = get("/patron/dashboard")
    assert "You have no current loans." in html and "You have no returned loans yet." in html

    login("staff")
    assert client.get("/patron/dashboard").status_code == 403
    _, html = get("/staff/reports")
    assert all(url in html for url in reports)
    first, html = get("/staff/reports/overdue")
    second, second_html = get("/staff/reports/overdue", page=2)
    all_rows = first["rows"] + second["rows"]
    assert first["paging"]["total"] == 22 and len(first["rows"]) == 20 and len(second["rows"]) == 2
    assert len({row["Loan_ID"] for row in all_rows}) == 22
    assert [row["overdue_days"] for row in all_rows] == [8, 5] + [2] * 20
    assert [row["Loan_ID"] for row in all_rows[2:]] == sorted(row["Loan_ID"] for row in all_rows[2:])
    assert first["rows"][0]["accrued_fine"] == Decimal("6.00")
    assert {(row["Catalog_ID"], row["Card_Number"]) for row in all_rows} == {(1, 1), *((i, 2) for i in range(9, 30))}
    assert first["phones"] == {2: ["555-0103"], 1: ["555-0101", "555-0102"]}
    for phrase in ("Test Patron", "b2@example.com", "555-0101", "555-0102", "1 Test St", "Test City, TX 75001", "Adult"):
        assert phrase in html
    assert "Page 2 of 2" in second_html

    top, html = get("/staff/reports/top-borrowed", month="2024-12")
    pairs = [(row["Catalog_ID"], row["loan_count"]) for row in top["rows"]]
    assert pairs == [(1, 22), (9, 3), (10, 2), (12, 2), (11, 1), (13, 1), (14, 1), (15, 1), (16, 1), (17, 1)]
    assert top["rows"][1]["Title"] == top["rows"][2]["Title"] == "Journal"
    assert "December 2024" in html
    assert [(row["Catalog_ID"], row["loan_count"]) for row in get("/staff/reports/top-borrowed", month="2025-01")[0]["rows"]] == [(10, 1)]
    assert "No loans were recorded" in get("/staff/reports/top-borrowed", month="1900-01")[1]
    for month in ("", "2024-13", "0001-01", "9999-12", "2024-12' OR '1'='1"):
        assert "month" in get("/staff/reports/top-borrowed", 400, month=month)[0]["error"]

    genre, html = get("/staff/reports/genre-membership", genre="Science")
    assert [(row["Membership_Type"], row["loan_count"]) for row in genre["rows"]] == [
        ("Adult", 22), ("Short", 1), ("Unused", 0),
    ]
    assert genre["total"] == 23 and "23 total loans" in html
    assert get("/staff/reports/genre-membership", genre="Music")[0]["total"] == 1
    assert get("/staff/reports/genre-membership", genre="Fiction")[0]["total"] == 0
    get("/staff/reports/genre-membership", 400, genre="' OR 1=1 --")

    token = client.get_cookie("pinecrest_csrf").value
    response = client.post("/staff/checkout", data={
        "csrf_token": token, "card_number": 3, "catalog_id": 30, "copy_number": 1,
    })
    assert response.status_code == 303
    login("patron", 3)
    dashboard, _ = get("/patron/dashboard")
    loan = dashboard["current"][0]["Loan_ID"]
    assert dashboard["current"][0]["Catalog_ID"] == 30
    query("""
        UPDATE LOAN SET Checkout_Date=CURRENT_DATE - INTERVAL 9 DAY, Due_Date=CURRENT_DATE - INTERVAL 2 DAY
        WHERE Loan_ID=%s
    """, (loan,))
    login("staff")
    assert client.post("/staff/return", data={"csrf_token": token, "loan_id": loan}).status_code == 303
    login("patron", 3)
    dashboard, _ = get("/patron/dashboard")
    assert not dashboard["current"] and dashboard["history"][0]["Loan_ID"] == loan
    assert dashboard["summary"]["total_fines"] == dashboard["history"][0]["Fine_Amount"] == Decimal("1.50")
    print("B6 dashboard, overdue and contact pagination, monthly top 10, genre totals, security, and B4 integration passed.")


def serve_fixture_dashboard():
    password = secrets.token_urlsafe(18)
    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode("ascii")
    query("UPDATE PATRON SET Password_Hash=%s WHERE Email='b2@example.com'", (password_hash,))
    query("UPDATE STAFF SET Password_Hash=%s WHERE Email='staff@example.com'", (password_hash,))
    print("Demo: http://127.0.0.1:5001", flush=True)
    print("Patron: b2@example.com | Staff: staff@example.com", flush=True)
    print(f"Temporary password for both fixture accounts: {password}", flush=True)
    app = create_app()
    app.config["SESSION_COOKIE_SECURE"] = False
    app.run(host="127.0.0.1", port=5001, debug=False, use_reloader=False)


def main(serve_demo=False):
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    test_db = f"pinecrest_b6_test_{uuid4().hex}"
    os.environ["DB_NAME"] = "information_schema"
    query(f"CREATE DATABASE `{test_db}`")
    os.environ["DB_NAME"] = test_db
    try:
        print(f"Using isolated MySQL database {test_db}", flush=True)
        run_sql(ROOT / "schema.sql", lambda sql: re.sub(
            r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "", sql,
        ))
        today = seed_reports()
        if serve_demo:
            serve_fixture_dashboard()
        else:
            test_views(today)
    finally:
        os.environ["DB_NAME"] = "information_schema"
        query(f"DROP DATABASE `{test_db}`")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve-demo", action="store_true", help="Serve the disposable fixtures on port 5001.")
    main(parser.parse_args().serve_demo)

