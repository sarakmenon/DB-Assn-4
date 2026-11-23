"""Reservation ownership and digital-capacity tests in disposable MySQL."""
import os
import re
import secrets
from datetime import datetime, time, timedelta
from uuid import uuid4

from app import create_app
from db import cancel_hold, end_access, place_hold, start_access
from test_b1 import ROOT, query, run_sql
from test_b2 import seed_catalog
from test_b4 import assert_one_winner


def seed_activity():
    seed_catalog()
    query("""
        INSERT INTO PATRON (F_Name, L_Name, Email, Street, Zip, Membership_Type, Join_Date)
        VALUES ('Second', 'Patron', 'second@example.com', '2 Test St', '75001', 'Adult', '2000-01-01'),
               ('Third', 'Patron', 'third@example.com', '3 Test St', '75001', 'Adult', '2000-01-01')
    """)
    query("""
        INSERT INTO ACCESSES (Card_Number, Catalog_ID, Access_Start, Access_End, Access_Type)
        VALUES (1, 6, NOW() + INTERVAL 1 DAY, NULL, 'Stream')
    """)


def test_routes():
    app = create_app()
    app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
    client = app.test_client()

    def login(role, user_id=1):
        with client.session_transaction() as session:
            session.update(role=role, user_id=user_id)

    write_paths = (
        "/patron/reservations/create", "/patron/reservations/1/cancel",
        "/patron/digital/borrow/4", "/patron/digital/stream/6", "/patron/digital/1/end",
    )
    for path in ("/patron/reservations", "/patron/digital-accesses"):
        assert client.get(path).location == "/login"
    for path in write_paths:
        assert client.post(path).location == "/login"
    login("staff")
    for path in ("/patron/reservations", "/patron/digital-accesses"):
        assert client.get(path).status_code == 403
    for path in write_paths:
        assert client.post(path).status_code == 403
    assert b"Place Hold" not in client.get("/catalog/1").data
    assert b"Borrow E-Book" not in client.get("/catalog/4").data

    login("patron", 2)
    dashboard = client.get("/patron/dashboard").data
    assert b"My Reservations" in dashboard and b"My Digital Accesses" in dashboard
    assert b"You have no reservations" in client.get("/patron/reservations").data
    assert b"Place Hold" in client.get("/catalog/1").data
    assert client.post("/patron/reservations/create").status_code == 400
    assert client.post("/patron/digital/borrow/4").status_code == 400
    assert client.get("/patron/digital/borrow/4").status_code == 405

    def post(path, status=303, **fields):
        token = client.get_cookie("pinecrest_csrf").value
        response = client.post(path, data={**fields, "csrf_token": token})
        assert response.status_code == status, response.get_data(as_text=True)
        return response

    create = "/patron/reservations/create"
    post(create, 400, catalog_id="x")
    post(create, 404, catalog_id=999)
    before_copies = query("SELECT Catalog_ID, Copy_Number, Status FROM COPY ORDER BY Catalog_ID, Copy_Number")
    before_loans = query("SELECT COUNT(*) FROM LOAN")
    assert post(create, catalog_id=1, card_number=1).location == "/patron/reservations"
    hold, patron, catalog, placed, status = query("SELECT * FROM RESERVES")[0]
    assert (patron, catalog, placed, status) == (2, 1, query("SELECT CURRENT_DATE")[0][0], "Pending")
    assert b"Your hold was placed" in client.get("/patron/reservations").data
    assert b"Alpha Guide" in client.get("/patron/reservations").data
    post(create, 409, catalog_id=1)

    login("patron", 3)
    assert b"Alpha Guide" not in client.get("/patron/reservations").data
    cancel = f"/patron/reservations/{hold}/cancel"
    post(cancel, 404)
    assert query("SELECT Reserve_Status FROM RESERVES WHERE Reservation_ID=%s", (hold,)) == [("Pending",)]

    login("patron", 2)
    post(cancel)
    assert query("SELECT * FROM RESERVES WHERE Reservation_ID=%s", (hold,)) == [
        (hold, patron, catalog, placed, "Cancelled"),
    ]
    html = client.get("/patron/reservations").data
    assert b"Your hold was cancelled" in html and b"Cancelled" in html and b"Cancel Hold" not in html
    post(cancel, 409)
    post(create, catalog_id=1)
    assert b"Pending" in client.get("/patron/reservations").data
    query("UPDATE RESERVES SET Reserve_Status='Fulfilled' WHERE Card_Number=2 AND Reserve_Status='Pending'")
    fulfilled = query("SELECT Reservation_ID FROM RESERVES WHERE Reserve_Status='Fulfilled'")[0][0]
    post(f"/patron/reservations/{fulfilled}/cancel", 409)
    post(create, catalog_id=1)
    post(create, catalog_id=4)
    assert query("SELECT Catalog_ID FROM RESERVES WHERE Card_Number=2 AND Reserve_Status='Pending' ORDER BY Catalog_ID") == [
        (1,), (4,),
    ]
    assert query("SELECT Catalog_ID, Copy_Number, Status FROM COPY ORDER BY Catalog_ID, Copy_Number") == before_copies
    assert query("SELECT COUNT(*) FROM LOAN") == before_loans

    def available(title):
        return f"{title}</a>".encode() in client.get(
            "/catalog", query_string={"available": "1", "title": title},
        ).data

    borrow = "/patron/digital/borrow/4"
    assert available("Delta Guide")
    assert b"Borrow E-Book" in client.get("/catalog/4").data
    post("/patron/digital/borrow/1", 400)
    post("/patron/digital/borrow/999", 404)
    post("/patron/digital/borrow/6", 400)
    post("/patron/digital/stream/4", 400)
    post(borrow, card_number=1, access_type="Stream")
    access, card, catalog, start, end, kind = query("SELECT * FROM ACCESSES WHERE Card_Number=2")[0]
    assert (card, catalog, end-start, kind) == (2, 4, timedelta(days=21), "Download")
    assert not available("Delta Guide")
    detail = client.get("/catalog/4").data
    assert b"<dt>Licenses currently free</dt><dd>0</dd>" in detail
    assert b"disabled>Borrow E-Book" in detail
    assert b"already have an active access" in post(borrow, 409).data

    login("patron", 3)
    assert b"Delta Guide" not in client.get("/patron/digital-accesses").data
    assert b"No e-book licenses" in post(borrow, 409).data
    post(f"/patron/digital/{access}/end", 404)
    login("patron", 2)
    assert b"End Access" in client.get("/patron/digital-accesses").data
    post(f"/patron/digital/{access}/end")
    assert available("Delta Guide")
    assert b"<dt>Licenses currently free</dt><dd>1</dd>" in client.get("/catalog/4").data
    post(f"/patron/digital/{access}/end", 409)
    assert b"Completed history" in client.get("/patron/digital-accesses").data
    assert query("SELECT Access_Start <= Access_End, Access_End <= NOW() FROM ACCESSES WHERE Access_ID=%s", (access,)) == [(1, 1)]

    stream = "/patron/digital/stream/6"
    assert available("Zeta Stream")
    post(stream)
    stream_id, start, end = query("""
        SELECT Access_ID, Access_Start, Access_End FROM ACCESSES
        WHERE Card_Number=2 AND Catalog_ID=6 AND Access_Type='Stream'
    """)[0]
    expiry = query("SELECT License_Expiry FROM STREAMING WHERE Catalog_ID=6")[0][0]
    assert end == min(start + timedelta(hours=2), datetime.combine(expiry + timedelta(days=1), time.min))
    assert not available("Zeta Stream")
    assert b"disabled>Start Stream" in client.get("/catalog/6").data
    login("patron", 3)
    assert b"No streaming slots" in post(stream, 409).data
    assert b"expired" in post("/patron/digital/stream/8", 409).data
    login("patron", 2)
    post(f"/patron/digital/{stream_id}/end")
    assert available("Zeta Stream")

    # New creation failure rolls back without changing history or consuming capacity.
    query("""
        CREATE TRIGGER test_access_insert_failure BEFORE INSERT ON ACCESSES
        FOR EACH ROW BEGIN
            IF NEW.Card_Number = 2 THEN
                SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Test access rollback';
            END IF;
        END
    """)
    before = query("SELECT COUNT(*) FROM ACCESSES")
    post(borrow, 503)
    assert query("SELECT COUNT(*) FROM ACCESSES") == before
    assert available("Delta Guide")
    query("DROP TRIGGER test_access_insert_failure")
    assert query("SELECT COUNT(*) FROM LOAN") == before_loans
    print("B5 patron routes, ownership, duration, history, rollback, and live availability assertions passed.")


def test_concurrency():
    hold = assert_one_winner([
        lambda db: place_hold(db, 2, 2),
        lambda db: place_hold(db, 2, 2),
    ])
    assert query("SELECT COUNT(*) FROM RESERVES WHERE Card_Number=2 AND Catalog_ID=2 AND Reserve_Status='Pending'") == [(1,)]

    def cancel(db):
        cancel_hold(db, 2, hold)
        return hold

    assert_one_winner([cancel, cancel])
    assert query("SELECT Reserve_Status FROM RESERVES WHERE Reservation_ID=%s", (hold,)) == [("Cancelled",)]
    for material, access_type in ((4, "Download"), (6, "Stream")):
        access = assert_one_winner([
            lambda db: start_access(db, 2, material, access_type),
            lambda db: start_access(db, 3, material, access_type),
        ])
        assert query("""SELECT COUNT(*) FROM ACCESSES
            WHERE Card_Number IN (2,3) AND Catalog_ID=%s AND Access_Type=%s
            AND Access_Start <= NOW() AND Access_End > NOW()""", (material, access_type)) == [(1,)]
        owner = query("SELECT Card_Number FROM ACCESSES WHERE Access_ID=%s", (access,))[0][0]

        def end(db):
            end_access(db, owner, access)
            return access

        assert_one_winner([end, end])
        assert query("SELECT Access_End <= NOW() FROM ACCESSES WHERE Access_ID=%s", (access,)) == [(1,)]
    print("Concurrent holds, cancellations, borrows, streams, and access endings passed.")


def main():
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    test_db = f"pinecrest_b5_test_{uuid4().hex}"
    os.environ["DB_NAME"] = "information_schema"
    query(f"CREATE DATABASE `{test_db}`")
    os.environ["DB_NAME"] = test_db
    try:
        print(f"Using isolated MySQL database {test_db}", flush=True)
        run_sql(ROOT / "schema.sql", lambda sql: re.sub(
            r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "", sql,
        ))
        seed_activity()
        test_routes()
        test_concurrency()
    finally:
        os.environ["DB_NAME"] = "information_schema"
        query(f"DROP DATABASE `{test_db}`")


if __name__ == "__main__":
    main()

