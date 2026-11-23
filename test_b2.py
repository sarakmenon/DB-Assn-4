"""Run catalog integration checks against controlled MySQL fixtures."""
import os
import re
import secrets
from html import unescape
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from flask import template_rendered

from app import create_app
from test_b1 import ROOT, query, run_sql


def seed_catalog():
    query("INSERT INTO ZIP_INFO VALUES ('75001', 'Test City', 'TX')")
    query("INSERT INTO MEMBERSHIP_RULES VALUES ('Adult', 5, 21, 0)")
    query("""
        INSERT INTO PATRON (F_Name, L_Name, Email, Street, Zip, Membership_Type, Join_Date)
        VALUES ('Test', 'Patron', 'b2@example.com', '1 Test St', '75001', 'Adult', '2000-01-01')
    """)
    query("""
        INSERT INTO STAFF (F_Name, L_Name, Email, Job_Title, Hire_Date)
        VALUES ('Test', 'Staff', 'staff@example.com', 'Librarian', '2000-01-01')
    """)
    query("INSERT INTO PUBLISHER (Name, Street, Zip) VALUES ('Test Press', '2 Test St', '75001')")
    query("INSERT INTO SECTION_FLOOR VALUES ('Test', 1)")
    query("INSERT INTO SHELF (Location_Desc, Section) VALUES ('Test shelf', 'Test')")
    query("INSERT INTO CREATOR (Name) VALUES ('Ada Rowan'), ('Grace Rowan')")
    query("""
        INSERT INTO MATERIAL (Catalog_ID, Title, Pub_Year, Genre, Language, Publisher_ID)
        VALUES
          (1, 'Alpha Guide', 1999, 'Science', 'English', 1),
          (2, 'Beta Audio', 2001, 'Music', 'English', 1),
          (3, 'Gamma Film', 2002, 'Drama', 'French', 1),
          (4, 'Delta Guide', 2020, 'Science', 'French', 1),
          (5, 'Epsilon Guide', 2021, 'Science', 'English', 1),
          (6, 'Zeta Stream', 2022, 'Drama', 'French', 1),
          (7, 'Eta Stream', 2022, 'Drama', 'French', 1),
          (8, 'Theta Stream', 2022, 'Drama', 'French', 1)
    """)
    for catalog_id in range(9, 49):
        query("""
            INSERT INTO MATERIAL (Catalog_ID, Title, Pub_Year, Genre, Language, Publisher_ID)
            VALUES (%s, 'Journal', 2010, 'Reference', 'English', 1)
        """, (catalog_id,))
    physical_ids = [1, 2, 3, *range(9, 49)]
    query("INSERT INTO PHYSICAL_MATERIAL VALUES " + ", ".join(["(%s)"] * len(physical_ids)), tuple(physical_ids))
    query("INSERT INTO DIGITAL_MATERIAL VALUES (4), (5), (6), (7), (8)")
    query("INSERT INTO BOOK VALUES (1, '0012345678901', 100, 'Paperback')")
    query("INSERT INTO CD VALUES (2, 5, 30)")
    query("INSERT INTO DVD (Catalog_ID, Runtime_Min) VALUES (3, 90)")
    query("INSERT INTO E_BOOK VALUES (4, 'PDF', 2, 2), (5, 'PDF', 2, 1)")
    query("""
        INSERT INTO STREAMING VALUES
          (6, 'https://example.test/6', CURRENT_DATE, 2),
          (7, 'https://example.test/7', CURRENT_DATE + INTERVAL 1 DAY, 1),
          (8, 'https://example.test/8', CURRENT_DATE - INTERVAL 1 DAY, 5)
    """)
    query("""
        INSERT INTO COPY (Catalog_ID, Copy_Number, Status, Acquisition_Date, `Condition`, Shelf_ID)
        VALUES (1, 1, 'Available', CURRENT_DATE, 'Good', 1),
               (1, 2, 'Available', CURRENT_DATE, 'Good', 1),
               (1, 3, 'Checked Out', CURRENT_DATE, 'Good', 1),
               (2, 1, 'Lost', CURRENT_DATE, 'Good', 1),
               (2, 2, 'Damaged', CURRENT_DATE, 'Good', 1),
               (2, 3, 'Checked Out', CURRENT_DATE, 'Good', 1)
    """)
    query("INSERT INTO CREATED_BY VALUES (1, 1, 'Author'), (1, 2, 'Author'), (4, 1, 'Author')")
    query("""
        INSERT INTO ACCESSES (Card_Number, Catalog_ID, Access_Start, Access_End, Access_Type)
        VALUES
          (1, 4, NOW() - INTERVAL 1 HOUR, NULL, 'Download'),
          (1, 4, NOW() - INTERVAL 2 HOUR, NOW() - INTERVAL 1 HOUR, 'Download'),
          (1, 4, NOW() + INTERVAL 1 DAY, NULL, 'Download'),
          (1, 4, NOW() - INTERVAL 1 HOUR, NULL, 'Stream'),
          (1, 5, NOW() - INTERVAL 1 HOUR, NOW() + INTERVAL 1 DAY, 'Download'),
          (1, 6, NOW() - INTERVAL 1 HOUR, NULL, 'Stream'),
          (1, 6, NOW() - INTERVAL 2 HOUR, NOW() - INTERVAL 1 HOUR, 'Stream'),
          (1, 6, NOW() - INTERVAL 1 HOUR, NULL, 'Download'),
          (1, 7, NOW() - INTERVAL 1 HOUR, NULL, 'Stream')
    """)


def test_catalog():
    app = create_app()
    app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
    client = app.test_client()
    assert client.get("/catalog").location == "/login"
    for role in ("patron", "staff"):
        with client.session_transaction() as session:
            session.update(user_id=1, role=role)
        assert b'href="/catalog"' in client.get(f"/{role}/dashboard").data
        assert client.get("/catalog").status_code == 200

    def search(status=200, **params):
        contexts = []

        def capture(sender, template, context, **extra):
            contexts.append(context)

        with template_rendered.connected_to(capture, app):
            response = client.get("/catalog", query_string=params)
        assert response.status_code == status, response.get_data(as_text=True)
        return contexts[0], response.get_data(as_text=True)

    def ids(**params):
        return [row["Catalog_ID"] for row in search(**params)[0]["rows"]]

    context, html = search()
    assert (context["total"], context["page"], context["pages"], len(context["rows"])) == (48, 1, 3, 20)
    assert "Page 1 of 3" in html and 'aria-disabled="true">Previous' in html
    assert 'value="Science"' in html and 'value="French"' in html
    assert ids(title="guide") == [1, 4, 5]
    assert ids(creator="rowan") == [1, 4]
    assert search(creator="rowan")[0]["rows"][0]["creators"] == ["Ada Rowan", "Grace Rowan"]
    assert ids(genre="Science") == [1, 4, 5]
    assert ids(language="French") == [4, 7, 3, 8, 6]
    assert ids(min_year=2021, sort="year") == [5, 6, 7, 8]
    assert ids(max_year=2001) == [1, 2]
    assert ids(min_year=2001, max_year=2020, sort="year", page=3)[-1] == 4

    for material_type, expected in {
        "Book": [1], "CD": [2], "DVD": [3], "E-Book": [4, 5], "Streaming": [7, 8, 6],
    }.items():
        assert ids(type=material_type) == expected
    assert ids(isbn="0012345678901") == [1]
    assert ids(isbn="001234567890") == []

    assert ids(available=1) == [1, 4, 6]
    context, html = search(title="guide")
    assert [row["free_units"] for row in context["rows"]] == [2, 1, 0]
    assert "2 available copies" in html and "1 free licenses" in html
    assert [row["free_units"] for row in search(type="Streaming")[0]["rows"]] == [0, 0, 1]
    assert ids(title="guide", creator="ada", genre="Science", language="French",
               min_year=2019, max_year=2021, type="E-Book", available=1) == [4]
    assert ids(isbn="0012345678901", language="French") == []

    assert ids(title="guide", sort="title", direction="asc") == [1, 4, 5]
    assert ids(title="guide", sort="title", direction="desc") == [5, 4, 1]
    assert ids(genre="Drama", sort="year", direction="asc") == [3, 6, 7, 8]
    assert ids(genre="Drama", sort="year", direction="desc") == [6, 7, 8, 3]

    params = {"title": "journal", "genre": "Reference", "language": "English",
              "min_year": 2010, "max_year": 2010, "sort": "year", "direction": "desc"}
    context, html = search(**params)
    assert (context["total"], context["pages"]) == (40, 2)
    href = unescape(re.search(r'<a href="([^"]+)">Next</a>', html)[1])
    assert parse_qs(urlsplit(href).query) == {
        **{key: [str(value)] for key, value in params.items()}, "page": ["2"],
    }
    context, html = search(**params, page=2)
    assert [row["Catalog_ID"] for row in context["rows"]] == list(range(29, 49))
    assert 'aria-disabled="true">Next' in html and 'aria-current="page">2' in html

    assert "minimum publication year" in search(status=400, min_year=2020, max_year=1900)[1]
    assert search(status=400, min_year="invalid")[0]["error"]
    assert search(status=400, type="Invalid")[0]["error"]
    for page in ("abc", "-4", "0"):
        assert search(page=page)[0]["page"] == 1
    assert search(page=999)[0]["page"] == 3
    context, html = search(title="missing", page=9)
    assert (context["total"], context["pages"], context["rows"]) == (0, 0, [])
    assert "No materials match" in html
    for key in ("title", "creator", "genre", "language", "isbn"):
        assert ids(**{key: "' OR 1=1 --"}) == []
    assert ids(title="%") == []
    assert search(sort="Title; DROP TABLE MATERIAL", direction="DROP")[0]["total"] == 48
    print("B2 catalog fixtures, filters, availability, sorting, pagination, and authorization passed.")


def main():
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    test_db = f"pinecrest_b2_test_{uuid4().hex}"
    os.environ["DB_NAME"] = "information_schema"
    query(f"CREATE DATABASE `{test_db}`")
    os.environ["DB_NAME"] = test_db
    try:
        print(f"Using isolated MySQL database {test_db}")
        run_sql(ROOT / "schema.sql", lambda sql: re.sub(
            r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "", sql,
        ))
        seed_catalog()
        test_catalog()
    finally:
        os.environ["DB_NAME"] = "information_schema"
        query(f"DROP DATABASE `{test_db}`")


if __name__ == "__main__":
    main()


