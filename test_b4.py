"""Staff circulation, rollback, and concurrency tests against disposable MySQL."""
import os
import re
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from app import create_app
from db import CirculationError, checkout_copy, connect, return_copy
from test_b1 import ROOT, query, run_sql
from test_b2 import seed_catalog


def seed_circulation():
    seed_catalog()
    query("UPDATE MEMBERSHIP_RULES SET Max_Loans = 1, Daily_Fine_Rate = 0.25 WHERE Membership_Type = 'Adult'")
    query("INSERT INTO MEMBERSHIP_RULES VALUES ('Short', 2, 7, 0.75)")
    query("""
        INSERT INTO PATRON (F_Name, L_Name, Email, Street, Zip, Membership_Type, Join_Date)
        VALUES ('Second', 'Patron', 'second@example.com', '1 Test St', '75001', 'Short', '2000-01-01'),
               ('Third', 'Patron', 'third@example.com', '1 Test St', '75001', 'Short', '2000-01-01')
    """)
    query("UPDATE COPY SET Status = 'Damaged' WHERE Catalog_ID = 1 AND Copy_Number = 2")
    for catalog_id in range(9, 22):
        query("""
            INSERT INTO COPY (Catalog_ID, Copy_Number, Status, Acquisition_Date, `Condition`, Shelf_ID)
            VALUES (%s, 1, 'Available', CURRENT_DATE, 'Good', 1)
        """, (catalog_id,))


def loan_fixture(card, catalog, days_until_due, *, returned=False, status="Checked Out"):
    query("UPDATE COPY SET Status = %s WHERE Catalog_ID = %s AND Copy_Number = 1", (status, catalog))
    query("""
        INSERT INTO LOAN (Checkout_Date, Due_Date, Return_Date, Employee_ID, Card_Number, Catalog_ID, Copy_Number)
        VALUES (CURRENT_DATE - INTERVAL 30 DAY, DATE_ADD(CURRENT_DATE, INTERVAL %s DAY),
                IF(%s, CURRENT_DATE - INTERVAL 1 DAY, NULL), 1, %s, %s, 1)
    """, (days_until_due, returned, card, catalog))
    return query("SELECT Loan_ID FROM LOAN WHERE Catalog_ID = %s ORDER BY Loan_ID DESC LIMIT 1", (catalog,))[0][0]


def stored_loan(loan_id):
    return query("""
        SELECT Checkout_Date, Due_Date, Return_Date, Fine_Amount, Employee_ID, Card_Number
        FROM LOAN WHERE Loan_ID = %s
    """, (loan_id,))[0]


def copy_status(catalog, copy=1):
    return query("SELECT Status FROM COPY WHERE Catalog_ID = %s AND Copy_Number = %s", (catalog, copy))[0][0]


def test_routes():
    app = create_app()
    app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
    client = app.test_client()
    for path in ("/staff/checkout", "/staff/return"):
        assert client.get(path).location == "/login"
        assert client.post(path).location == "/login"
    with client.session_transaction() as session:
        session.update(user_id=1, role="patron")
    for path in ("/staff/checkout", "/staff/return"):
        assert client.get(path).status_code == 403
        assert client.post(path).status_code == 403
    assert b"Checkout</a>" not in client.get("/catalog/1").data
    with client.session_transaction() as session:
        session.update(user_id=1, role="staff")

    def post(path, data, status):
        token = client.get_cookie("pinecrest_csrf").value
        response = client.post(path, data={**data, "csrf_token": token})
        assert response.status_code == status, response.get_data(as_text=True)
        return response

    def checkout(card, catalog, copy=1, status=303):
        return post("/staff/checkout", {
            "card_number": card, "catalog_id": catalog, "copy_number": copy,
            "due_date": "2099-12-31", "max_loans": 1000, "employee_id": 99999,
        }, status)

    def return_loan(loan_id, status=303):
        return post("/staff/return", {"loan_id": loan_id, "fine": "999.99", "return_date": "2099-12-31"}, status)

    assert b"Check Out a Copy" in client.get("/staff/dashboard").data
    assert b"/staff/checkout?material=1" in client.get("/catalog/1").data
    assert client.post("/staff/checkout").status_code == 400
    assert client.post("/staff/return").status_code == 400
    assert client.get("/staff/checkout?patron=999").status_code == 404
    assert client.get("/staff/checkout?patron=B2%40example.com&material=Alpha").status_code == 200
    preview = client.get("/staff/checkout?patron=B2%40example.com&material=1&copy=1").data
    for text in (b"Test Patron", b"0 of 1", b"Adult", b"Alpha Guide", b"Due date", b"Confirm Checkout"):
        assert text in preview

    checkout("abc", 1, status=400)
    checkout(999, 1, status=404)
    checkout(1, 999, status=404)
    checkout(1, 4, status=404)
    checkout(1, 1, 999, status=404)
    for copy, label in ((1, b"Lost"), (2, b"Damaged"), (3, b"Checked Out")):
        assert label in checkout(1, 2, copy, status=409).data

    historical = loan_fixture(1, 9, -4, returned=True, status="Available")
    assert b"Alpha Guide" in client.get("/catalog?available=1").data
    result = checkout(1, 1)
    assert result.location == "/staff/checkout"
    assert b"Checkout date" in client.get(result.location).data
    loan = query("SELECT Loan_ID FROM LOAN WHERE Catalog_ID=1 AND Return_Date IS NULL")[0][0]
    today = query("SELECT CURRENT_DATE")[0][0]
    assert stored_loan(loan) == (today, today + timedelta(days=21), None, Decimal("0.00"), 1, 1)
    assert copy_status(1) == "Checked Out"
    assert b"Alpha Guide" not in client.get("/catalog?available=1").data
    assert b"<dt>Available copies</dt><dd>0</dd>" in client.get("/catalog/1").data
    assert b"maximum loan limit" in checkout(1, 9, status=409).data

    for search in (f"loan={loan}", "patron=1", "patron=b2%40example.com",
                   "catalog_id=1&copy=1", "title=Alpha"):
        rows = client.get("/staff/return?" + search)
        assert rows.status_code == 200 and b"Alpha Guide" in rows.data and b"Confirm Return" in rows.data
    result = return_loan(loan)
    receipt = client.get(result.location).data
    assert b"Fine $0.00" in receipt and b"Copy status Available" in receipt
    assert copy_status(1) == "Available"
    assert stored_loan(loan) == (today, today + timedelta(days=21), today, Decimal("0.00"), 1, 1)
    assert b"Alpha Guide" in client.get("/catalog?available=1").data
    assert b"<dt>Available copies</dt><dd>1</dd>" in client.get("/catalog/1").data
    assert b"already been returned" in return_loan(loan, 409).data
    assert stored_loan(historical)[2] is not None
    return_loan("nonnumeric", 400)
    return_loan(999999, 404)

    checkout(2, 10)
    short = query("SELECT Loan_ID FROM LOAN WHERE Catalog_ID=10")[0][0]
    assert stored_loan(short)[1] == today + timedelta(days=7)
    checkout(2, 11)
    checkout(2, 12, status=409)
    on_time = loan_fixture(3, 12, 0)
    return_loan(on_time)
    assert stored_loan(on_time)[2:4] == (today, Decimal("0.00"))
    overdue = loan_fixture(1, 13, -4)
    checkout(1, 14, status=409)
    return_loan(overdue)
    assert stored_loan(overdue)[2:4] == (today, Decimal("1.00"))
    short_overdue = loan_fixture(3, 14, -4)
    return_loan(short_overdue)
    assert stored_loan(short_overdue)[2:4] == (today, Decimal("3.00"))

    inconsistent = loan_fixture(3, 15, -1, status="Available")
    assert b"already has an active loan" in checkout(1, 15, status=409).data
    return_loan(inconsistent, 409)
    query("UPDATE COPY SET Status='Lost' WHERE Catalog_ID=15 AND Copy_Number=1")
    return_loan(inconsistent, 409)
    assert copy_status(15) == "Lost" and stored_loan(inconsistent)[2] is None

    failing_return = loan_fixture(1, 17, -1)
    query("""
        CREATE TRIGGER test_copy_update_failure BEFORE UPDATE ON COPY
        FOR EACH ROW BEGIN
            IF OLD.Catalog_ID IN (16, 17) THEN
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Test copy update rollback';
            END IF;
        END
    """)
    checkout(3, 16, status=503)
    assert copy_status(16) == "Available"
    assert query("SELECT Loan_ID FROM LOAN WHERE Catalog_ID=16") == []
    return_loan(failing_return, 503)
    assert copy_status(17) == "Checked Out" and stored_loan(failing_return)[2:4] == (None, Decimal("0.00"))

    count_before = query("SELECT COUNT(*) FROM LOAN")[0][0]
    guarded = subprocess.run([sys.executable, str(ROOT / "generate_data.py")],
                             cwd=ROOT, capture_output=True, text=True)
    assert guarded.returncode != 0 and "Existing LOAN records were preserved" in guarded.stderr
    assert query("SELECT COUNT(*) FROM LOAN")[0][0] == count_before
    print("B4 staff forms, borrowing rules, fines, rollback, generator guard, and catalog integration passed.")


def assert_one_winner(operations):
    barrier = Barrier(2)

    def run(operation):
        with connect() as connection:
            barrier.wait(timeout=10)
            try:
                return operation(connection)
            except CirculationError as error:
                assert error.status == 409
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, operations))
    assert sum(result is not None for result in results) == 1
    return next(result for result in results if result is not None)


def test_concurrency():
    # Free the Adult patron's existing fixture so both can contend for copy 18.
    query("UPDATE LOAN SET Return_Date = CURRENT_DATE WHERE Catalog_ID = 17")
    winner = assert_one_winner([
        lambda db: checkout_copy(db, 1, 1, 18, 1),
        lambda db: checkout_copy(db, 1, 3, 18, 1),
    ])
    assert query("SELECT COUNT(*) FROM LOAN WHERE Catalog_ID=18 AND Return_Date IS NULL") == [(1,)]
    loan = winner["Loan_ID"]
    assert_one_winner([lambda db: return_copy(db, loan), lambda db: return_copy(db, loan)])
    assert copy_status(18) == "Available"
    assert stored_loan(loan)[2] is not None

    assert_one_winner([
        lambda db: checkout_copy(db, 1, 1, 19, 1),
        lambda db: checkout_copy(db, 1, 1, 20, 1),
    ])
    assert query("SELECT COUNT(*) FROM LOAN WHERE Card_Number=1 AND Return_Date IS NULL") == [(1,)]
    print("Concurrent checkout and return requests preserved copy exclusivity and patron limits.")


def main():
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    test_db = f"pinecrest_b4_test_{uuid4().hex}"
    os.environ["DB_NAME"] = "information_schema"
    query(f"CREATE DATABASE `{test_db}`")
    os.environ["DB_NAME"] = test_db
    try:
        print(f"Using isolated MySQL database {test_db}", flush=True)
        run_sql(ROOT / "schema.sql", lambda sql: re.sub(
            r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "", sql,
        ))
        seed_circulation()
        test_routes()
        test_concurrency()
    finally:
        os.environ["DB_NAME"] = "information_schema"
        query(f"DROP DATABASE `{test_db}`")


if __name__ == "__main__":
    main()

