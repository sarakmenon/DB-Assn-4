"""Verify material specialization in a randomly named disposable MySQL database."""
import os
import re
from datetime import date
from uuid import uuid4

from mysql.connector import Error, errorcode

from db import connect, material_creation
from test_b1 import ROOT, query, run_sql
from test_b2 import seed_catalog
from test_b4 import loan_fixture


def expect_failure(error_type, operation, errno=None):
    try:
        operation()
    except error_type as exc:
        if errno is not None:
            assert exc.errno == errno, exc
    else:
        raise AssertionError(f"Expected {error_type.__name__}")


def verify_specialization():
    tables = (
        "MATERIAL", "PHYSICAL_MATERIAL", "DIGITAL_MATERIAL", "BOOK", "CD", "DVD",
        "E_BOOK", "STREAMING", "COPY", "CREATED_BY", "LOAN", "RESERVES", "ACCESSES",
    )
    before = {table: set(query(f"SELECT * FROM {table}")) for table in tables}
    material = ("New material", 2024, "Test", "English", 1)
    examples = (
        ("BOOK", "PHYSICAL", ("9780000000999", 150, "Hardcover")),
        ("CD", "PHYSICAL", (6, 42)),
        ("DVD", "PHYSICAL", (90, None, "1")),
        ("E_BOOK", "DIGITAL", ("EPUB", 2.5, 4)),
        ("STREAMING", "DIGITAL", ("https://example.test/new", date(2028, 12, 31), 2)),
    )

    with connect() as connection:
        with material_creation(connection) as create:
            ids = {
                kind: create(category, kind, material, details)
                for kind, category, details in examples
            }

        for kind, category, details in examples:
            catalog_id = ids[kind]
            opposite = "DIGITAL" if category == "PHYSICAL" else "PHYSICAL"
            assert query("SELECT * FROM MATERIAL WHERE Catalog_ID=%s", (catalog_id,)) == [
                (catalog_id, *material)
            ]
            assert query(f"SELECT * FROM {kind} WHERE Catalog_ID=%s", (catalog_id,)) == [
                (catalog_id, *details)
            ]
            assert query(f"SELECT * FROM {category}_MATERIAL WHERE Catalog_ID=%s", (catalog_id,)) == [
                (catalog_id,)
            ]
            expect_failure(Error, lambda: query(
                f"INSERT INTO {opposite}_MATERIAL (Catalog_ID) VALUES (%s)", (catalog_id,)
            ), errorcode.ER_SIGNAL_EXCEPTION)

        def invalid(category, kind):
            with material_creation(connection) as create:
                create(category, kind, material, (6, 42))

        for category, kind in (("OTHER", "CD"), ("DIGITAL", "CD"), ("PHYSICAL", "OTHER")):
            expect_failure(ValueError, lambda: invalid(category, kind))

        def failed_batch():
            with material_creation(connection) as create:
                create("PHYSICAL", "CD", ("Rolled back sibling", *material[1:]), (6, 42))
                expect_failure(Error, lambda: create(
                    "PHYSICAL", "BOOK", ("Rolled back book", *material[1:]), examples[0][2]
                ), errorcode.ER_DUP_ENTRY)

        # Even catching the failed concrete INSERT inside the batch must prevent commit.
        expect_failure(RuntimeError, failed_batch)

    assert query("SELECT Title FROM MATERIAL WHERE Title LIKE 'Rolled back %'") == []
    assert set(query("SELECT * FROM MATERIAL")) == before["MATERIAL"] | {
        (catalog_id, *material) for catalog_id in ids.values()
    }

    expect_failure(Error, lambda: query("""
        INSERT INTO COPY (Catalog_ID, Copy_Number, Acquisition_Date, `Condition`, Shelf_ID)
        VALUES (%s, 1, CURRENT_DATE, 'Good', 1)
    """, (ids["E_BOOK"],)), errorcode.ER_NO_REFERENCED_ROW_2)
    expect_failure(Error, lambda: query("""
        INSERT INTO ACCESSES (Card_Number, Catalog_ID, Access_Start, Access_Type)
        VALUES (1, %s, NOW(), 'Download')
    """, (ids["BOOK"],)), errorcode.ER_NO_REFERENCED_ROW_2)

    # Verify the deliberately retained direct-SQL bypass using a committed insert.
    query("""
        INSERT INTO MATERIAL (Title, Pub_Year, Genre, Language, Publisher_ID)
        VALUES ('Direct SQL orphan', 2024, 'Test', 'English', 1)
    """)
    assert query("""
        SELECT m.Title FROM MATERIAL m
        LEFT JOIN PHYSICAL_MATERIAL p USING (Catalog_ID)
        LEFT JOIN DIGITAL_MATERIAL d USING (Catalog_ID)
        WHERE p.Catalog_ID IS NULL AND d.Catalog_ID IS NULL
    """) == [("Direct SQL orphan",)]

    for table in tables:
        after = set(query(f"SELECT * FROM {table}"))
        assert before[table] <= after, table
        if table in ("COPY", "CREATED_BY", "LOAN", "RESERVES", "ACCESSES"):
            assert before[table] == after, table
    print("All five types, disjointness, category validation, rollback, foreign keys, and existing rows verified.")
    print("Direct SQL INSERT committed an orphan as expected.")


def main():
    test_db = f"pinecrest_material_test_{uuid4().hex}"
    os.environ["DB_NAME"] = "information_schema"
    query(f"CREATE DATABASE `{test_db}`")
    os.environ["DB_NAME"] = test_db
    try:
        print(f"Using isolated MySQL database {test_db}", flush=True)
        run_sql(ROOT / "schema.sql", lambda sql: re.sub(
            r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "", sql,
        ))
        seed_catalog()
        loan_fixture(1, 1, 5)
        query("""
            INSERT INTO RESERVES (Card_Number, Catalog_ID, Reserve_Date)
            VALUES (1, 2, CURRENT_DATE)
        """)
        verify_specialization()
    finally:
        os.environ["DB_NAME"] = "information_schema"
        query(f"DROP DATABASE `{test_db}`")


if __name__ == "__main__":
    main()
