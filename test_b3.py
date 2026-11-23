"""Run material-detail checks with controlled copy and digital-access fixtures."""
import os
import re
import secrets
from html import unescape
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from flask import template_rendered

from app import create_app
from test_b1 import ROOT, query, run_sql
from test_b2 import seed_catalog


def seed_detail():
    seed_catalog()
    query("UPDATE CREATED_BY SET Role = 'Editor, Illustrator' WHERE Catalog_ID = 1 AND Creator_ID = 2")
    query("UPDATE DVD SET MPAA_Rating = 'PG', Region_Code = '1' WHERE Catalog_ID = 3")
    query("""
        INSERT INTO COPY (Catalog_ID, Copy_Number, Status, Acquisition_Date, `Condition`, Shelf_ID)
        VALUES (1, 4, 'Lost', '2020-02-01', 'Good', 1), (1, 5, 'Damaged', '2020-02-02', 'Fair', 1)
    """)
    query("""
        INSERT INTO ACCESSES (Card_Number, Catalog_ID, Access_Start, Access_End, Access_Type)
        VALUES (1, 5, NOW() - INTERVAL 1 HOUR, NULL, 'Download'),
               (1, 6, NOW() + INTERVAL 1 DAY, NULL, 'Stream'),
               (1, 8, NOW() - INTERVAL 1 HOUR, NULL, 'Stream')
    """)


def test_detail():
    app = create_app()
    app.config.update(TESTING=True, SESSION_COOKIE_SECURE=False)
    client = app.test_client()

    assert client.get("/catalog/1").location == "/login"
    for role in ("patron", "staff"):
        with client.session_transaction() as session:
            session.update(user_id=1, role=role)
        assert client.get("/catalog/1").status_code == 200

    def get(path, status=200, **args):
        contexts = []

        def capture(sender, template, context, **extra):
            contexts.append(context)

        with template_rendered.connected_to(capture, app):
            response = client.get(path, query_string=args or None)
        assert response.status_code == status, response.get_data(as_text=True)
        return contexts[0], response.get_data(as_text=True)

    _, html = get("/catalog", isbn="0012345678901")
    title_link = unescape(re.search(r'<a href="([^"]+)">Alpha Guide</a>', html)[1])
    assert urlsplit(title_link).path == "/catalog/1"
    book, html = get(title_link)
    assert "<h1>Alpha Guide</h1>" in html
    for label, value in (
        ("Catalog ID", "1"), ("Material type", "Book"), ("Genre", "Science"),
        ("Language", "English"), ("Publication year", "1999"), ("Publisher", "Test Press"),
        ("ISBN", "0012345678901"), ("Page count", "100"), ("Format", "Paperback"),
        ("Total copies", "5"), ("Available copies", "2"),
    ):
        assert f"<dt>{label}</dt><dd>{value}</dd>" in html
    assert "Track count" not in html and "File format" not in html
    assert book["creators"] == [
        {"Name": "Ada Rowan", "Role": "Author"},
        {"Name": "Grace Rowan", "Role": "Editor, Illustrator"},
    ]
    assert all(token in html for token in ("Ada Rowan", "Grace Rowan", "Editor, Illustrator"))
    assert [copy["Copy_Number"] for copy in book["copies"]] == [1, 2, 3, 4, 5]
    assert [copy["Status"] for copy in book["copies"]] == [
        "Available", "Available", "Checked Out", "Lost", "Damaged",
    ]
    for copy in book["copies"]:
        assert (copy["Location_Desc"], copy["Section"], copy["Floor"]) == ("Test shelf", "Test", 1)
        assert f">{copy['Status']}</span>" in html
    assert all(token in html for token in ("Test shelf", "2020-02-02", "Fair", "<td>1</td>"))

    _, html = get("/catalog/2")
    assert "<dt>Track count</dt><dd>5</dd>" in html and "<dt>Duration</dt><dd>30 min</dd>" in html
    assert "<dt>Available copies</dt><dd>0</dd>" in html
    assert "No creators are listed" in html and "Grace Rowan" not in html
    _, html = get("/catalog/3")
    assert "<dt>Runtime</dt><dd>90 min</dd>" in html
    assert "<dt>MPAA rating</dt><dd>PG</dd>" in html and "<dt>Region code</dt><dd>1</dd>" in html
    assert "No physical copies are listed" in html

    for item, in_use, free, label in (
        (4, 1, 1, "Licenses"), (5, 2, 0, "Licenses"),
        (6, 1, 1, "Streams"), (7, 1, 0, "Streams"), (8, 0, 0, "Streams"),
    ):
        detail, html = get(f"/catalog/{item}")
        assert (detail["material"]["units_in_use"], detail["material"]["free_units"]) == (in_use, free)
        assert f"<dt>{label} currently in use</dt><dd>{in_use}</dd>" in html
        assert f"<dt>{label} currently free</dt><dd>{free}</dd>" in html
        assert "Physical copies" not in html
    _, html = get("/catalog/4")
    assert "<dt>File format</dt><dd>PDF</dd>" in html and "<dt>File size</dt><dd>2.00 MB</dd>" in html
    assert "<dt>Total licenses</dt><dd>2</dd>" in html
    _, html = get("/catalog/5")
    assert "No e-book licenses are currently free." in html
    _, html = get("/catalog/6")
    assert "<dt>License expiration date</dt>" in html and "<dt>Maximum concurrent streams</dt><dd>2</dd>" in html
    assert "https://example.test/6" not in html
    assert "No streaming slots are currently free." in get("/catalog/7")[1]
    assert "The streaming license has expired." in get("/catalog/8")[1]

    for query_args in ({"min_year": 1999, "max_year": 2002}, {"type": "E-Book"}, {"type": "Streaming"}):
        catalog, _ = get("/catalog", **query_args)
        for row in catalog["rows"]:
            detail, _ = get(f"/catalog/{row['Catalog_ID']}")
            assert row["free_units"] == detail["material"]["free_units"]

    params = {"title": "journal", "genre": "Reference", "language": "English",
              "min_year": "2010", "max_year": "2010", "sort": "year", "direction": "desc", "page": "2"}
    _, html = get("/catalog", **params)
    link = unescape(re.search(r'<a href="([^"]+)">Journal</a>', html)[1])
    assert urlsplit(link).path == "/catalog/29"
    detail, html = get(link)
    assert detail["material"]["Catalog_ID"] == 29
    back = unescape(re.search(r'<a href="([^"]+)">&larr; Back to Catalog</a>', html)[1])
    assert urlsplit(back).path == "/catalog"
    assert parse_qs(urlsplit(back).query) == {key: [value] for key, value in params.items()}
    assert get(back)[0]["page"] == 2

    for invalid in (0, 999, 2147483648):
        context, html = get(f"/catalog/{invalid}", status=404, next="https://example.test/",
                            _external="1", _scheme="https")
        assert context["back_url"] == "/catalog"
        assert "<h1" in html and "Material not found" in html
    print("B3 material links, metadata, creators, copies, digital availability, and safe navigation passed.")


def main():
    os.environ["SECRET_KEY"] = secrets.token_hex(32)
    test_db = f"pinecrest_b3_test_{uuid4().hex}"
    os.environ["DB_NAME"] = "information_schema"
    query(f"CREATE DATABASE `{test_db}`")
    os.environ["DB_NAME"] = test_db
    try:
        print(f"Using isolated MySQL database {test_db}")
        run_sql(ROOT / "schema.sql", lambda sql: re.sub(
            r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "", sql,
        ))
        seed_detail()
        test_detail()
    finally:
        os.environ["DB_NAME"] = "information_schema"
        query(f"DROP DATABASE `{test_db}`")


if __name__ == "__main__":
    main()

