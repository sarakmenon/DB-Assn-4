"""MySQL connection and all runtime application queries.

Routes call the operations below. Keep each operation's SQL and transaction
boundaries here so the application workload can be reviewed in one place.
"""
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import os
import re

import mysql.connector
from dotenv import load_dotenv
from mysql.connector import Error, errorcode


def connect():
    load_dotenv()
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", os.getenv("MYSQL_PASSWORD", "")),
        database=os.getenv("DB_NAME", "pinecrest_library"),
        connection_timeout=5,
    )


# Catalog creation

MATERIAL_CREATION_TYPES = {
    "BOOK": ("PHYSICAL", """
        INSERT INTO BOOK (Catalog_ID, ISBN, Page_Count, Format) VALUES (%s, %s, %s, %s)
    """),
    "CD": ("PHYSICAL", """
        INSERT INTO CD (Catalog_ID, Track_Count, Duration_Min) VALUES (%s, %s, %s)
    """),
    "DVD": ("PHYSICAL", """
        INSERT INTO DVD (Catalog_ID, Runtime_Min, MPAA_Rating, Region_Code) VALUES (%s, %s, %s, %s)
    """),
    "E_BOOK": ("DIGITAL", """
        INSERT INTO E_BOOK (Catalog_ID, File_Format, File_Size_MB, Num_Licenses) VALUES (%s, %s, %s, %s)
    """),
    "STREAMING": ("DIGITAL", """
        INSERT INTO STREAMING (Catalog_ID, Access_URL, License_Expiry, Max_Streams) VALUES (%s, %s, %s, %s)
    """),
}

CATEGORY_INSERTS = {
    "PHYSICAL": "INSERT INTO PHYSICAL_MATERIAL (Catalog_ID) VALUES (%s)",
    "DIGITAL": "INSERT INTO DIGITAL_MATERIAL (Catalog_ID) VALUES (%s)",
}


@contextmanager
def material_creation(connection):
    """Commit a batch of complete materials or roll the entire batch back.

    The connection must be idle. Any failed insertion invalidates the batch.
    A detail factory may use the allocated catalog ID for seeded attributes.
    """
    connection.start_transaction()
    failed = False
    try:
        with connection.cursor() as cursor:
            def insert(category, material_type, material, details):
                expected_category, subtype_sql = MATERIAL_CREATION_TYPES.get(material_type, (None, None))
                if category not in CATEGORY_INSERTS or category != expected_category:
                    raise ValueError("Invalid material category or concrete type for that category")

                cursor.execute("""
                    INSERT INTO MATERIAL (Title, Pub_Year, Genre, Language, Publisher_ID)
                    VALUES (%s, %s, %s, %s, %s)
                """, material)
                catalog_id = cursor.lastrowid
                cursor.execute(CATEGORY_INSERTS[category], (catalog_id,))
                if callable(details):
                    details = details(catalog_id)
                cursor.execute(subtype_sql, (catalog_id, *details))
                return catalog_id

            def create(category, material_type, material, details):
                nonlocal failed
                if failed:
                    raise RuntimeError("Material creation batch has already failed.")
                try:
                    return insert(category, material_type, material, details)
                except BaseException:
                    failed = True
                    raise

            yield create
        if failed:
            raise RuntimeError("Material creation failed. The batch was rolled back.")
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


# Accounts and registration

ACCOUNT_TABLES = {"patron": ("PATRON", "Card_Number"), "staff": ("STAFF", "Employee_ID")}


def registration_memberships(connection):
    with connection.cursor() as cursor:
        cursor.execute("SELECT Membership_Type FROM MEMBERSHIP_RULES ORDER BY Membership_Type")
        return [row[0] for row in cursor.fetchall()]


def registration_zip(connection, zip_code):
    with connection.cursor() as cursor:
        cursor.execute("SELECT Zip FROM ZIP_INFO WHERE Zip = %s", (zip_code,))
        row = cursor.fetchone()
        return row[0] if row else None


def register_patron(connection, fields, zip_code, phones, password_hash):
    with connection.cursor() as cursor:
        try:
            cursor.execute(
                """
                INSERT INTO PATRON
                    (F_Name, L_Name, Email, Street, Zip, Membership_Type, Join_Date, Password_Hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (fields["first_name"], fields["last_name"], fields["email"], fields["street"],
                 zip_code, fields["membership"], date.today(), password_hash),
            )
        except Error as error:
            connection.rollback()
            if error.errno == errorcode.ER_DUP_ENTRY:
                return False
            raise
        try:
            card_number = cursor.lastrowid
            cursor.executemany(
                "INSERT INTO PATRON_PHONE (Card_Number, Phone) VALUES (%s, %s)",
                [(card_number, phone) for phone in phones],
            )
            connection.commit()
        except Error:
            connection.rollback()
            raise
    return True


def login_account(connection, role, email):
    # SQL identifiers come from the fixed account table map.
    table, key = ACCOUNT_TABLES[role]
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {key}, Password_Hash FROM {table} WHERE Email = %s", (email,))
        return cursor.fetchone()


def staff_name(connection, employee_id):
    with connection.cursor() as cursor:
        cursor.execute("SELECT F_Name, L_Name FROM STAFF WHERE Employee_ID = %s", (employee_id,))
        return cursor.fetchone()


def initialize_staff_hash(connection, email, password_hash):
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE STAFF SET Password_Hash = %s WHERE Email = %s AND Password_Hash IS NULL",
            (password_hash, email),
        )
        initialized = cursor.rowcount == 1
        connection.commit()
    return initialized


# Catalog search and shared availability SQL

PAGE_SIZE = 20
FILTER_FIELDS = ("title", "creator", "genre", "language", "min_year", "max_year", "type", "isbn")
CATALOG_LINK_FIELDS = (*FILTER_FIELDS, "available", "sort", "direction", "page")
MATERIAL_TYPES = {
    "Book": "BOOK", "CD": "CD", "DVD": "DVD", "E-Book": "E_BOOK",
    "Streaming": "STREAMING",
}
SORT_COLUMNS = {"title": "Title", "year": "Pub_Year"}
SORT_DIRECTIONS = {"asc": "ASC", "desc": "DESC"}

AVAILABLE_COPIES = """
    SELECT COUNT(*) FROM COPY cp
    WHERE cp.Catalog_ID = m.Catalog_ID AND cp.Status = 'Available'
"""
ACTIVE_ACCESS_WINDOW = """
    a.Access_Start <= %(as_of)s
    AND (a.Access_End IS NULL OR a.Access_End > %(as_of)s)
"""
ACTIVE_ACCESSES = """
    SELECT COUNT(*) FROM ACCESSES a
    WHERE a.Catalog_ID = m.Catalog_ID AND a.Access_Type = '{access_type}'
      AND """ + ACTIVE_ACCESS_WINDOW
ACTIVE_DOWNLOADS = ACTIVE_ACCESSES.format(access_type="Download")
ACTIVE_STREAMS = ACTIVE_ACCESSES.format(access_type="Stream")
STREAM_LICENSE_VALID = "s.License_Expiry >= DATE(%(as_of)s)"
AVAILABLE_NOW = f"""
    (
        EXISTS (
            SELECT 1 FROM COPY cp
            WHERE cp.Catalog_ID = m.Catalog_ID AND cp.Status = 'Available'
        )
        OR EXISTS (
            SELECT 1 FROM E_BOOK e
            WHERE e.Catalog_ID = m.Catalog_ID AND e.Num_Licenses > ({ACTIVE_DOWNLOADS})
        )
        OR EXISTS (
            SELECT 1 FROM STREAMING s
            WHERE s.Catalog_ID = m.Catalog_ID AND {STREAM_LICENSE_VALID}
              AND s.Max_Streams > ({ACTIVE_STREAMS})
        )
    )
"""


MATERIAL_TYPE = """
    CASE
        WHEN b.Catalog_ID IS NOT NULL THEN 'Book'
        WHEN cd.Catalog_ID IS NOT NULL THEN 'CD'
        WHEN dvd.Catalog_ID IS NOT NULL THEN 'DVD'
        WHEN e.Catalog_ID IS NOT NULL THEN 'E-Book'
        WHEN s.Catalog_ID IS NOT NULL THEN 'Streaming'
        WHEN p.Catalog_ID IS NOT NULL THEN 'Physical'
        WHEN d.Catalog_ID IS NOT NULL THEN 'Digital'
        ELSE 'Unclassified'
    END
"""
FREE_UNITS = f"""
    CASE
        WHEN p.Catalog_ID IS NOT NULL THEN ({AVAILABLE_COPIES})
        WHEN e.Catalog_ID IS NOT NULL THEN GREATEST(0, e.Num_Licenses - ({ACTIVE_DOWNLOADS}))
        WHEN s.Catalog_ID IS NOT NULL THEN
            CASE WHEN {STREAM_LICENSE_VALID}
                 THEN GREATEST(0, s.Max_Streams - ({ACTIVE_STREAMS}))
                 ELSE 0 END
    END
"""
AVAILABILITY_LABEL = """
    CASE
        WHEN p.Catalog_ID IS NOT NULL THEN 'available copies'
        WHEN e.Catalog_ID IS NOT NULL THEN 'free licenses'
        WHEN s.Catalog_ID IS NOT NULL THEN 'free streaming slots'
    END
"""
SUBTYPE_JOINS = """
LEFT JOIN PHYSICAL_MATERIAL p ON p.Catalog_ID = m.Catalog_ID
LEFT JOIN DIGITAL_MATERIAL d ON d.Catalog_ID = m.Catalog_ID
LEFT JOIN BOOK b ON b.Catalog_ID = m.Catalog_ID
LEFT JOIN CD cd ON cd.Catalog_ID = m.Catalog_ID
LEFT JOIN DVD dvd ON dvd.Catalog_ID = m.Catalog_ID
LEFT JOIN E_BOOK e ON e.Catalog_ID = m.Catalog_ID
LEFT JOIN STREAMING s ON s.Catalog_ID = m.Catalog_ID
"""


def like_pattern(value):
    # Treat LIKE metacharacters entered in the form as literal text.
    return "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def parse_filters(args):
    filters = {
        key: args.get(key, "").strip()
        for key in FILTER_FIELDS
    }
    filters["available"] = "1" if args.get("available") == "1" else ""
    filters["sort"] = args.get("sort") if args.get("sort") in SORT_COLUMNS else "title"
    filters["direction"] = args.get("direction") if args.get("direction") in SORT_DIRECTIONS else "asc"
    if filters["type"] and filters["type"] not in MATERIAL_TYPES:
        raise ValueError("Select a valid material type.")
    years = {}
    for key in ("min_year", "max_year"):
        raw = filters[key]
        if raw:
            if len(raw) != 4 or not raw.isascii() or not raw.isdecimal() or not 1000 <= int(raw) <= 2100:
                raise ValueError("Enter a publication year between 1000 and 2100.")
            years[key] = int(raw)
    if years.get("min_year", 1000) > years.get("max_year", 2100):
        raise ValueError("The minimum publication year must be at most the maximum year.")
    return filters, years


def search_queries(filters, years, as_of):
    conditions = []
    params = {"as_of": as_of}
    if filters["title"]:
        conditions.append(
            "MATCH(m.Title) AGAINST (%(title)s IN NATURAL LANGUAGE MODE)"
        )
        params["title"] = filters["title"]
    if filters["creator"]:
        conditions.append("""
            EXISTS (
                SELECT 1 FROM CREATED_BY cb JOIN CREATOR c ON c.Creator_ID = cb.Creator_ID
                WHERE cb.Catalog_ID = m.Catalog_ID AND c.Name LIKE %(creator)s ESCAPE '!'
            )
        """)
        params["creator"] = like_pattern(filters["creator"])
    for key, column in (("genre", "Genre"), ("language", "Language")):
        if filters[key]:
            conditions.append(f"m.{column} = %({key})s")
            params[key] = filters[key]
    for key, operator in (("min_year", ">="), ("max_year", "<=")):
        if key in years:
            conditions.append(f"m.Pub_Year {operator} %({key})s")
            params[key] = years[key]
    if filters["type"]:
        table = MATERIAL_TYPES[filters["type"]]
        conditions.append(f"EXISTS (SELECT 1 FROM {table} t WHERE t.Catalog_ID = m.Catalog_ID)")
    if filters["isbn"]:
        conditions.append("""
            EXISTS (SELECT 1 FROM BOOK isbn WHERE isbn.Catalog_ID = m.Catalog_ID AND isbn.ISBN = %(isbn)s)
        """)
        params["isbn"] = filters["isbn"]
    if filters["available"]:
        conditions.append(AVAILABLE_NOW)

    source = " FROM MATERIAL m"
    if conditions:
        source += " WHERE " + " AND ".join(conditions)
    column = SORT_COLUMNS[filters["sort"]]
    direction = SORT_DIRECTIONS[filters["direction"]]
    order = f" ORDER BY m.{column} {direction}, m.Catalog_ID ASC"
    count_sql = "SELECT COUNT(*)" + source
    page_sql = (
        "SELECT m.Catalog_ID, m.Title, m.Genre, m.Language, m.Pub_Year"
        + source + order + " LIMIT %(limit)s OFFSET %(offset)s"
    )
    return count_sql, page_sql, params


def page_details(cursor, rows, as_of):
    by_id = {row["Catalog_ID"]: row for row in rows}
    if not by_id:
        return

    params = {f"id{i}": catalog_id for i, catalog_id in enumerate(by_id)}
    ids = ", ".join(f"%({key})s" for key in params)
    cursor.execute(f"""
        SELECT cb.Catalog_ID, c.Name
        FROM CREATED_BY cb JOIN CREATOR c ON c.Creator_ID = cb.Creator_ID
        WHERE cb.Catalog_ID IN ({ids})
        ORDER BY c.Name, c.Creator_ID
    """, params)
    for row in rows:
        row["creators"] = []
    for creator in cursor.fetchall():
        by_id[creator["Catalog_ID"]]["creators"].append(creator["Name"])

    params["as_of"] = as_of
    cursor.execute(f"""
        SELECT m.Catalog_ID, b.ISBN,
            {MATERIAL_TYPE} AS material_type,
            {FREE_UNITS} AS free_units,
            {AVAILABILITY_LABEL} AS availability_label
        FROM MATERIAL m
        {SUBTYPE_JOINS}
        WHERE m.Catalog_ID IN ({ids})
    """, params)
    for detail in cursor.fetchall():
        by_id[detail["Catalog_ID"]].update(detail)


def load_catalog(connection, args):
    connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    with connection.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT DISTINCT Genre FROM MATERIAL ORDER BY Genre")
        genres = [row["Genre"] for row in cursor.fetchall()]
        cursor.execute("SELECT DISTINCT Language FROM MATERIAL ORDER BY Language")
        languages = [row["Language"] for row in cursor.fetchall()]
        options = {"genres": genres, "languages": languages, "types": MATERIAL_TYPES}

        try:
            filters, years = parse_filters(args)
        except ValueError as error:
            return {**options, "filters": args, "error": str(error)}, 400
        try:
            requested_page = max(1, int(args.get("page", "1")))
        except ValueError:
            requested_page = 1

        cursor.execute("SELECT CURRENT_TIMESTAMP AS as_of")
        as_of = cursor.fetchone()["as_of"]
        count_sql, page_sql, params = search_queries(filters, years, as_of)
        cursor.execute(count_sql, params)
        total = cursor.fetchone()["COUNT(*)"]
        pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
        page = min(requested_page, max(1, pages))
        cursor.execute(page_sql, {**params, "limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE})
        rows = cursor.fetchall()
        page_details(cursor, rows, as_of)

    return {
        **options, "filters": filters, "rows": rows,
        "total": total, "pages": pages, "page": page,
        "nearby": range(max(1, page - 2), min(pages, page + 2) + 1),
        "link_filters": {key: value for key, value in filters.items() if value},
    }, 200


# Material detail

def load_material_detail(connection, catalog_id):
    if not 1 <= catalog_id <= 2_147_483_647:
        return None
    connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    with connection.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT CURRENT_TIMESTAMP AS as_of")
        params = {"catalog_id": catalog_id, "as_of": cursor.fetchone()["as_of"]}
        cursor.execute(f"""
            SELECT m.Catalog_ID, m.Title, m.Genre, m.Language, m.Pub_Year,
                pub.Name AS Publisher, {MATERIAL_TYPE} AS material_type,
                {FREE_UNITS} AS free_units, {AVAILABILITY_LABEL} AS availability_label,
                p.Catalog_ID IS NOT NULL AS is_physical,
                b.ISBN, b.Page_Count, b.Format,
                cd.Track_Count, cd.Duration_Min,
                dvd.Runtime_Min, dvd.MPAA_Rating, dvd.Region_Code,
                e.File_Format, e.File_Size_MB, e.Num_Licenses,
                s.License_Expiry, s.Max_Streams,
                CASE
                    WHEN e.Catalog_ID IS NOT NULL THEN ({ACTIVE_DOWNLOADS})
                    WHEN s.Catalog_ID IS NOT NULL THEN
                        CASE WHEN {STREAM_LICENSE_VALID} THEN ({ACTIVE_STREAMS}) ELSE 0 END
                END AS units_in_use,
                s.Catalog_ID IS NOT NULL AND NOT ({STREAM_LICENSE_VALID}) AS license_expired
            FROM MATERIAL m
            JOIN PUBLISHER pub ON pub.Publisher_ID = m.Publisher_ID
            {SUBTYPE_JOINS}
            WHERE m.Catalog_ID = %(catalog_id)s
        """, params)
        material = cursor.fetchone()
        if material is None:
            return None

        cursor.execute("""
            SELECT c.Name, cb.Role
            FROM CREATED_BY cb
            JOIN CREATOR c ON c.Creator_ID = cb.Creator_ID
            WHERE cb.Catalog_ID = %s
            ORDER BY c.Name, c.Creator_ID
        """, (catalog_id,))
        creators = cursor.fetchall()

        copies = []
        if material["is_physical"]:
            cursor.execute("""
                SELECT cp.Copy_Number, cp.Status, cp.`Condition`, cp.Acquisition_Date,
                    sh.Location_Desc, sh.Section, sf.Floor
                FROM COPY cp
                JOIN SHELF sh ON sh.Shelf_ID = cp.Shelf_ID
                JOIN SECTION_FLOOR sf ON sf.Section = sh.Section
                WHERE cp.Catalog_ID = %s
                ORDER BY cp.Copy_Number
            """, (catalog_id,))
            copies = cursor.fetchall()
    return {"material": material, "creators": creators, "copies": copies}


# Physical circulation and shared patron lookups

MAX_INT = 2_147_483_647
MAX_LOAN_ID = 9_223_372_036_854_775_807
SEARCH_LIMIT = 30


class CirculationError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def identifier(value, label, maximum=MAX_INT):
    if (not value or not value.isascii() or not value.isdecimal()
            or len(value) > len(str(maximum)) or not 1 <= int(value) <= maximum):
        raise CirculationError(f"Enter a valid {label}.")
    return int(value)


def find_patron(cursor, search):
    if "@" in search:
        cursor.execute("SELECT Card_Number FROM PATRON WHERE Email = %s", (search.lower(),))
        match = cursor.fetchone()
        if match is None:
            raise CirculationError("Patron not found.", 404)
        return match["Card_Number"]
    return identifier(search, "patron card number or email")


def get_patron(cursor, card_number, lock=False):
    cursor.execute("""
        SELECT Card_Number, F_Name, L_Name, Membership_Type FROM PATRON
        WHERE Card_Number = %s
    """ + (" FOR UPDATE" if lock else ""), (card_number,))
    patron = cursor.fetchone()
    if patron is None:
        raise CirculationError("Patron not found.", 404)
    return patron


def membership_rules(cursor, patron, lock=False):
    cursor.execute("""
        SELECT Max_Loans, Loan_Period_Days, Daily_Fine_Rate
        FROM MEMBERSHIP_RULES WHERE Membership_Type = %s
    """ + (" FOR SHARE" if lock else ""), (patron["Membership_Type"],))
    rules = cursor.fetchone()
    if rules is None:
        raise CirculationError("Membership rules are unavailable.", 409)
    return {**patron, **rules}


def active_loan_count(cursor, card_number):
    cursor.execute("""
        SELECT COUNT(*) AS active_count FROM LOAN
        WHERE Card_Number = %s AND Return_Date IS NULL
    """, (card_number,))
    return cursor.fetchone()["active_count"]


def database_today(cursor):
    cursor.execute("SELECT CURRENT_DATE AS today")
    return cursor.fetchone()["today"]


def checkout_preview(connection, patron_search, material_search, copy_search):
    if copy_search and not material_search:
        raise CirculationError("Enter a catalog ID or title with the copy number.")
    result = {}
    with connection.cursor(dictionary=True) as cursor:
        if patron_search:
            card = find_patron(cursor, patron_search)
            result["patron"] = membership_rules(cursor, get_patron(cursor, card))
            result["active_count"] = active_loan_count(cursor, card)
            result["checkout_date"] = database_today(cursor)
            result["due_date"] = result["checkout_date"] + timedelta(days=result["patron"]["Loan_Period_Days"])

        if material_search:
            by_id = material_search.isdecimal()
            condition = "m.Catalog_ID = %s" if by_id else "m.Title LIKE %s ESCAPE '!'"
            value = identifier(material_search, "catalog ID") if by_id else like_pattern(material_search)
            cursor.execute(f"""
                SELECT m.Catalog_ID, m.Title FROM MATERIAL m
                JOIN PHYSICAL_MATERIAL p ON p.Catalog_ID = m.Catalog_ID
                WHERE {condition} ORDER BY m.Title, m.Catalog_ID LIMIT %s
            """, (value, SEARCH_LIMIT))
            result["materials"] = cursor.fetchall()
            if not result["materials"]:
                raise CirculationError("No matching physical material was found.", 404)
            if len(result["materials"]) == 1:
                result["material"] = result["materials"][0]
                cursor.execute("""
                    SELECT Copy_Number, Status FROM COPY WHERE Catalog_ID = %s ORDER BY Copy_Number
                """, (result["material"]["Catalog_ID"],))
                result["copies"] = cursor.fetchall()
                if copy_search:
                    copy_number = identifier(copy_search, "copy number")
                    result["copy"] = next(
                        (copy for copy in result["copies"] if copy["Copy_Number"] == copy_number), None,
                    )
                    if result["copy"] is None:
                        raise CirculationError("Copy not found for that material.", 404)
    return result


def lock_copy(cursor, catalog_id, copy_number):
    # COPY's foreign key to PHYSICAL_MATERIAL ensures every matched copy is physical.
    cursor.execute("""
        SELECT Status FROM COPY WHERE Catalog_ID = %s AND Copy_Number = %s FOR UPDATE
    """, (catalog_id, copy_number))
    copy = cursor.fetchone()
    if copy is None:
        raise CirculationError("Copy not found for that material.", 404)
    return copy["Status"]


def other_active_loan(cursor, catalog_id, copy_number, excluded_loan=0):
    cursor.execute("""
        SELECT Loan_ID FROM LOAN
        WHERE Catalog_ID = %s AND Copy_Number = %s AND Return_Date IS NULL AND Loan_ID <> %s
        LIMIT 1
    """, (catalog_id, copy_number, excluded_loan))
    return cursor.fetchone() is not None


def set_copy_status(cursor, catalog_id, copy_number, status):
    cursor.execute("""
        UPDATE COPY SET Status = %s WHERE Catalog_ID = %s AND Copy_Number = %s
    """, (status, catalog_id, copy_number))


def checkout_copy(connection, employee_id, card_number, catalog_id, copy_number):
    connection.start_transaction(isolation_level="READ COMMITTED")
    try:
        with connection.cursor(dictionary=True) as cursor:
            # Both operations lock patron, then copy, then an existing loan if needed.
            patron = get_patron(cursor, card_number, lock=True)
            status = lock_copy(cursor, catalog_id, copy_number)
            patron = membership_rules(cursor, patron, lock=True)
            if status != "Available":
                raise CirculationError(f"Copy unavailable. Its status is {status}.", 409)
            if other_active_loan(cursor, catalog_id, copy_number):
                raise CirculationError("Copy unavailable because it already has an active loan.", 409)
            if active_loan_count(cursor, card_number) >= patron["Max_Loans"]:
                raise CirculationError("The patron has reached their maximum loan limit.", 409)

            today = database_today(cursor)
            due = today + timedelta(days=patron["Loan_Period_Days"])
            cursor.execute("""
                INSERT INTO LOAN
                  (Checkout_Date, Due_Date, Return_Date, Fine_Amount, Employee_ID,
                   Card_Number, Catalog_ID, Copy_Number)
                VALUES (%s, %s, NULL, 0.00, %s, %s, %s, %s)
            """, (today, due, employee_id, card_number, catalog_id, copy_number))
            loan_id = cursor.lastrowid
            set_copy_status(cursor, catalog_id, copy_number, "Checked Out")
            cursor.execute("SELECT Title FROM MATERIAL WHERE Catalog_ID = %s", (catalog_id,))
            title = cursor.fetchone()["Title"]
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {**patron, "Loan_ID": loan_id, "Title": title, "Copy_Number": copy_number,
            "Checkout_Date": today, "Due_Date": due}


def calculate_fine(today, due_date, rate):
    days = max(0, (today - due_date).days)
    return days, (days * rate).quantize(Decimal("0.01"))


def find_returns(connection, args):
    conditions = ["l.Return_Date IS NULL"]
    params = []
    with connection.cursor(dictionary=True) as cursor:
        for field, label, column, maximum in (
            ("loan", "loan ID", "l.Loan_ID", MAX_LOAN_ID),
            ("catalog_id", "catalog ID", "l.Catalog_ID", MAX_INT),
            ("copy", "copy number", "l.Copy_Number", MAX_INT),
        ):
            value = args.get(field, "").strip()
            if value:
                conditions.append(f"{column} = %s")
                params.append(identifier(value, label, maximum))
        if args.get("copy", "").strip() and not args.get("catalog_id", "").strip():
            raise CirculationError("Enter a catalog ID with the copy number.")
        if args.get("patron", "").strip():
            conditions.append("l.Card_Number = %s")
            params.append(find_patron(cursor, args["patron"].strip()))
        if args.get("title", "").strip():
            conditions.append("m.Title LIKE %s ESCAPE '!'")
            params.append(like_pattern(args["title"].strip()))
        if not params:
            return []

        where = " AND ".join(conditions)
        cursor.execute(f"""
            SELECT l.Loan_ID, l.Copy_Number, l.Checkout_Date, l.Due_Date, m.Title,
                p.F_Name, p.L_Name, r.Daily_Fine_Rate
            FROM LOAN l
            JOIN MATERIAL m ON m.Catalog_ID = l.Catalog_ID
            JOIN PATRON p ON p.Card_Number = l.Card_Number
            JOIN MEMBERSHIP_RULES r ON r.Membership_Type = p.Membership_Type
            WHERE {where}
            ORDER BY l.Loan_ID DESC LIMIT %s
        """, (*params, SEARCH_LIMIT))
        rows = cursor.fetchall()
        today = database_today(cursor)
        for row in rows:
            row["days"], row["fine"] = calculate_fine(today, row["Due_Date"], row["Daily_Fine_Rate"])
        if not rows and args.get("loan", "").strip():
            raise CirculationError("No matching active loan. The loan may already have been returned.", 404)
        return rows


def return_copy(connection, loan_id):
    connection.start_transaction(isolation_level="READ COMMITTED")
    try:
        with connection.cursor(dictionary=True) as cursor:
            # Find the keys first without taking the loan lock out of order.
            cursor.execute("""
                SELECT Card_Number, Catalog_ID, Copy_Number, Return_Date
                FROM LOAN WHERE Loan_ID = %s
            """, (loan_id,))
            loan = cursor.fetchone()
            if loan is None:
                raise CirculationError("Loan ID not found.", 404)
            if loan["Return_Date"] is not None:
                raise CirculationError("This loan has already been returned.", 409)

            patron = get_patron(cursor, loan["Card_Number"], lock=True)
            catalog_id, copy_number = loan["Catalog_ID"], loan["Copy_Number"]
            status = lock_copy(cursor, catalog_id, copy_number)
            cursor.execute("""
                SELECT Card_Number, Catalog_ID, Copy_Number, Checkout_Date, Due_Date, Return_Date
                FROM LOAN WHERE Loan_ID = %s FOR UPDATE
            """, (loan_id,))
            current = cursor.fetchone()
            if not current or any(current[key] != loan[key] for key in ("Card_Number", "Catalog_ID", "Copy_Number")):
                raise CirculationError("The selected loan changed. Search again and retry.", 409)
            if current["Return_Date"] is not None:
                raise CirculationError("This loan has already been returned.", 409)
            if status != "Checked Out" or other_active_loan(cursor, catalog_id, copy_number, loan_id):
                raise CirculationError(
                    "Copy status or active loan records are inconsistent. No return was recorded.", 409,
                )

            patron = membership_rules(cursor, patron, lock=True)
            today = database_today(cursor)
            if today < current["Checkout_Date"]:
                raise CirculationError("The checkout date is in the future. No return was recorded.", 409)
            days, fine = calculate_fine(today, current["Due_Date"], patron["Daily_Fine_Rate"])
            cursor.execute("""
                UPDATE LOAN SET Return_Date = %s, Fine_Amount = %s WHERE Loan_ID = %s
            """, (today, fine, loan_id))
            set_copy_status(cursor, catalog_id, copy_number, "Available")
            cursor.execute("SELECT Title FROM MATERIAL WHERE Catalog_ID = %s", (catalog_id,))
            title = cursor.fetchone()["Title"]
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {**patron, "Loan_ID": loan_id, "Title": title, "Copy_Number": copy_number,
            "Return_Date": today, "days": days, "fine": fine, "Status": "Available"}


# Reservations and digital access

MAX_ACTIVITY_ID = 9_223_372_036_854_775_807
STREAM_DURATION = timedelta(hours=2)


@contextmanager
def patron_transaction(connection, card_number):
    connection.start_transaction(isolation_level="READ COMMITTED")
    try:
        with connection.cursor(dictionary=True) as cursor:
            patron = get_patron(cursor, card_number, lock=True)
            yield cursor, patron
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def place_hold(connection, card_number, catalog_id):
    with patron_transaction(connection, card_number) as (cursor, _):
        cursor.execute("SELECT Catalog_ID FROM MATERIAL WHERE Catalog_ID = %s FOR SHARE", (catalog_id,))
        if cursor.fetchone() is None:
            raise CirculationError("Material not found.", 404)
        # This patron is locked until commit, including when no pending row exists yet.
        cursor.execute("""
            SELECT Reservation_ID FROM RESERVES
            WHERE Card_Number = %s AND Catalog_ID = %s AND Reserve_Status = 'Pending'
            LIMIT 1
        """, (card_number, catalog_id))
        if cursor.fetchone() is not None:
            raise CirculationError("You already have a pending hold on this title.", 409)
        cursor.execute("""
            INSERT INTO RESERVES (Card_Number, Catalog_ID, Reserve_Date, Reserve_Status)
            VALUES (%s, %s, CURRENT_DATE, 'Pending')
        """, (card_number, catalog_id))
        return cursor.lastrowid


def reservations_for(connection, card_number):
    with connection.cursor(dictionary=True) as cursor:
        cursor.execute(f"""
            SELECT r.Reservation_ID, r.Catalog_ID, r.Reserve_Date, r.Reserve_Status,
                   m.Title, {MATERIAL_TYPE} AS material_type
            FROM RESERVES r JOIN MATERIAL m ON m.Catalog_ID = r.Catalog_ID
            {SUBTYPE_JOINS}
            WHERE r.Card_Number = %s
            ORDER BY (r.Reserve_Status = 'Pending') DESC, r.Reserve_Date DESC, r.Reservation_ID DESC
        """, (card_number,))
        return cursor.fetchall()


def cancel_hold(connection, card_number, reservation_id):
    with patron_transaction(connection, card_number) as (cursor, _):
        cursor.execute("""
            SELECT Reserve_Status FROM RESERVES
            WHERE Reservation_ID = %s AND Card_Number = %s FOR UPDATE
        """, (reservation_id, card_number))
        hold = cursor.fetchone()
        if hold is None:
            raise CirculationError("Reservation not found in your account.", 404)
        if hold["Reserve_Status"] != "Pending":
            raise CirculationError("Only pending reservations can be cancelled.", 409)
        cursor.execute("""
            UPDATE RESERVES SET Reserve_Status = 'Cancelled'
            WHERE Reservation_ID = %s AND Card_Number = %s AND Reserve_Status = 'Pending'
        """, (reservation_id, card_number))


def lock_digital_title(cursor, catalog_id):
    # Begin and end both acquire patron, then the same digital capacity row.
    cursor.execute("SELECT Catalog_ID FROM DIGITAL_MATERIAL WHERE Catalog_ID = %s FOR UPDATE", (catalog_id,))
    if cursor.fetchone() is None:
        cursor.execute("SELECT Catalog_ID FROM MATERIAL WHERE Catalog_ID = %s", (catalog_id,))
        if cursor.fetchone() is None:
            raise CirculationError("Material not found.", 404)
        raise CirculationError("This material does not support digital access.")


def database_now(cursor):
    cursor.execute("SELECT CURRENT_TIMESTAMP AS as_of")
    return cursor.fetchone()["as_of"]


def start_access(connection, card_number, catalog_id, access_type):
    with patron_transaction(connection, card_number) as (cursor, patron):
        lock_digital_title(cursor, catalog_id)
        if access_type == "Download":
            cursor.execute("SELECT Num_Licenses AS capacity FROM E_BOOK WHERE Catalog_ID = %s FOR SHARE", (catalog_id,))
            capacity = cursor.fetchone()
            if capacity is None:
                raise CirculationError("This material is not an e-book.")
            rules = membership_rules(cursor, patron, lock=True)
            duration = timedelta(days=rules["Loan_Period_Days"])
            unavailable = "No e-book licenses are available."
        else:
            cursor.execute("""
                SELECT Max_Streams AS capacity, License_Expiry
                FROM STREAMING WHERE Catalog_ID = %s FOR SHARE
            """, (catalog_id,))
            capacity = cursor.fetchone()
            if capacity is None:
                raise CirculationError("This material is not a streaming title.")
            duration = STREAM_DURATION
            unavailable = "No streaming slots are available."

        now = database_now(cursor)
        end = now + duration
        if access_type == "Stream":
            expiry = capacity["License_Expiry"]
            if expiry < now.date():
                raise CirculationError("The streaming license has expired.", 409)
            if end.date() > expiry:
                end = datetime.combine(end.date(), time.min)

        cursor.execute(f"""
            SELECT COUNT(*) AS used, COUNT(CASE WHEN a.Card_Number = %(card)s THEN 1 END) AS own
            FROM ACCESSES a
            WHERE a.Catalog_ID = %(catalog_id)s AND a.Access_Type = %(access_type)s
              AND {ACTIVE_ACCESS_WINDOW}
        """, {"catalog_id": catalog_id, "access_type": access_type, "card": card_number, "as_of": now})
        usage = cursor.fetchone()
        if usage["own"]:
            raise CirculationError("You already have an active access for this title.", 409)
        if usage["used"] >= capacity["capacity"]:
            raise CirculationError(unavailable, 409)
        cursor.execute("""
            INSERT INTO ACCESSES (Card_Number, Catalog_ID, Access_Start, Access_End, Access_Type)
            VALUES (%s, %s, %s, %s, %s)
        """, (card_number, catalog_id, now, end, access_type))
        return cursor.lastrowid


def accesses_for(connection, card_number):
    with connection.cursor(dictionary=True) as cursor:
        now = database_now(cursor)
        cursor.execute(f"""
            SELECT a.Access_ID, a.Catalog_ID, a.Access_Type, a.Access_Start, a.Access_End, m.Title,
                {MATERIAL_TYPE} AS material_type,
                CASE WHEN {ACTIVE_ACCESS_WINDOW} THEN 'Active'
                     WHEN a.Access_Start > %(as_of)s THEN 'Scheduled'
                     ELSE 'Completed' END AS access_status
            FROM ACCESSES a JOIN MATERIAL m ON m.Catalog_ID = a.Catalog_ID
            {SUBTYPE_JOINS}
            WHERE a.Card_Number = %(card)s
            ORDER BY a.Access_Start DESC, a.Access_ID DESC
        """, {"card": card_number, "as_of": now})
        groups = {"Active": [], "Completed": [], "Scheduled": []}
        for row in cursor.fetchall():
            groups[row["access_status"]].append(row)
        return groups


def end_access(connection, card_number, access_id):
    with patron_transaction(connection, card_number) as (cursor, _):
        cursor.execute("""
            SELECT Catalog_ID FROM ACCESSES WHERE Access_ID = %s AND Card_Number = %s
        """, (access_id, card_number))
        row = cursor.fetchone()
        if row is None:
            raise CirculationError("Digital access not found in your account.", 404)
        lock_digital_title(cursor, row["Catalog_ID"])
        now = database_now(cursor)
        cursor.execute(f"""
            UPDATE ACCESSES a SET Access_End = %(as_of)s
            WHERE a.Access_ID = %(access_id)s AND a.Card_Number = %(card)s
              AND a.Catalog_ID = %(catalog_id)s AND {ACTIVE_ACCESS_WINDOW}
        """, {"access_id": access_id, "card": card_number, "catalog_id": row["Catalog_ID"], "as_of": now})
        if cursor.rowcount != 1:
            raise CirculationError("Only active sessions can be ended.", 409)


# Patron dashboard and staff reports

OVERDUE_COUNT_SQL = """
SELECT COUNT(*) AS total FROM LOAN
WHERE Return_Date IS NULL AND Due_Date < %(today)s
"""
OVERDUE_ROWS_SQL = """
SELECT l.Loan_ID, l.Catalog_ID, l.Copy_Number, l.Checkout_Date, l.Due_Date,
       m.Title, p.Card_Number, p.F_Name, p.L_Name, p.Email, p.Street, p.Zip,
       z.City, z.State, p.Membership_Type,
       DATEDIFF(%(today)s, l.Due_Date) AS overdue_days,
       DATEDIFF(%(today)s, l.Due_Date) * r.Daily_Fine_Rate AS accrued_fine
FROM (
    SELECT Loan_ID, Catalog_ID, Copy_Number, Checkout_Date, Due_Date, Card_Number
    FROM LOAN
    WHERE Return_Date IS NULL AND Due_Date < %(today)s
    ORDER BY Due_Date ASC, Loan_ID ASC
    LIMIT %(limit)s OFFSET %(offset)s
) AS l
JOIN MATERIAL m ON m.Catalog_ID = l.Catalog_ID
JOIN PATRON p ON p.Card_Number = l.Card_Number
JOIN ZIP_INFO z ON z.Zip = p.Zip
JOIN MEMBERSHIP_RULES r ON r.Membership_Type = p.Membership_Type
ORDER BY l.Due_Date ASC, l.Loan_ID ASC
"""
TOP_BORROWED_SQL = f"""
SELECT m.Catalog_ID, m.Title, {MATERIAL_TYPE} AS material_type, ranked.loan_count
FROM (
    SELECT Catalog_ID, COUNT(*) AS loan_count
    FROM LOAN
    WHERE Checkout_Date >= %s AND Checkout_Date < %s
    GROUP BY Catalog_ID
    ORDER BY loan_count DESC, Catalog_ID ASC
    LIMIT 10
) AS ranked
JOIN MATERIAL m ON m.Catalog_ID = ranked.Catalog_ID
{SUBTYPE_JOINS}
ORDER BY ranked.loan_count DESC, m.Catalog_ID ASC
"""
GENRE_MEMBERSHIP_SQL = """
SELECT r.Membership_Type, COALESCE(t.loan_count, 0) AS loan_count,
       SUM(COALESCE(t.loan_count, 0)) OVER () AS total
FROM MEMBERSHIP_RULES r
LEFT JOIN (
    SELECT p.Membership_Type, SUM(a.loan_count) AS loan_count
    FROM (
        SELECT l.Card_Number, COUNT(*) AS loan_count
        FROM MATERIAL m
        JOIN LOAN l ON l.Catalog_ID = m.Catalog_ID
        WHERE m.Genre = %s
        GROUP BY l.Card_Number
    ) AS a
    JOIN PATRON p ON p.Card_Number = a.Card_Number
    GROUP BY p.Membership_Type
) AS t ON t.Membership_Type = r.Membership_Type
ORDER BY loan_count DESC, r.Membership_Type ASC
"""


def pagination(raw_page, total):
    pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    try:
        page = max(1, int(raw_page))
    except (TypeError, ValueError):
        page = 1
    page = min(page, max(1, pages))
    return {"page": page, "pages": pages, "total": total, "offset": (page - 1) * PAGE_SIZE}


def patron_loan_dashboard(connection, card_number, raw_page):
    connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    with connection.cursor(dictionary=True) as cursor:
        cursor.execute("""
            SELECT p.F_Name, p.L_Name, r.Max_Loans, r.Daily_Fine_Rate
            FROM PATRON p JOIN MEMBERSHIP_RULES r ON r.Membership_Type = p.Membership_Type
            WHERE p.Card_Number = %s
        """, (card_number,))
        patron = cursor.fetchone()
        if patron is None:
            return None

        today = database_today(cursor)
        params = {"card": card_number, "today": today, "rate": patron["Daily_Fine_Rate"]}
        cursor.execute("""
            SELECT COUNT(CASE WHEN Return_Date IS NULL THEN 1 END) AS active_count,
                COUNT(CASE WHEN Return_Date IS NULL AND Due_Date < %(today)s THEN 1 END) AS overdue_count,
                COUNT(Return_Date) AS history_count,
                COALESCE(SUM(CASE WHEN Return_Date IS NULL AND Due_Date < %(today)s
                    THEN DATEDIFF(%(today)s, Due_Date) * %(rate)s END), 0.00) AS accrued_total,
                COALESCE(SUM(CASE WHEN Return_Date IS NOT NULL
                    THEN Fine_Amount END), 0.00) AS recorded_total
            FROM LOAN WHERE Card_Number = %(card)s
        """, params)
        summary = cursor.fetchone()
        summary["total_fines"] = summary["accrued_total"] + summary["recorded_total"]
        history_paging = pagination(raw_page, summary["history_count"])
        cursor.execute(f"""
            SELECT l.Loan_ID, l.Catalog_ID, l.Copy_Number, l.Checkout_Date, l.Due_Date,
                m.Title, {MATERIAL_TYPE} AS material_type,
                DATEDIFF(l.Due_Date, %(today)s) AS days_remaining,
                CASE WHEN l.Due_Date < %(today)s THEN 'Overdue'
                     WHEN l.Due_Date = %(today)s THEN 'Due Today'
                     ELSE 'Active' END AS loan_status
            FROM LOAN l JOIN MATERIAL m ON m.Catalog_ID = l.Catalog_ID
            {SUBTYPE_JOINS}
            WHERE l.Card_Number = %(card)s AND l.Return_Date IS NULL
            ORDER BY l.Due_Date ASC, l.Loan_ID ASC
        """, params)
        current = cursor.fetchall()
        for row in current:
            _, row["accrued_fine"] = calculate_fine(today, row["Due_Date"], patron["Daily_Fine_Rate"])

        cursor.execute(f"""
            SELECT l.Loan_ID, l.Catalog_ID, l.Copy_Number, l.Checkout_Date, l.Due_Date,
                l.Return_Date, l.Fine_Amount, m.Title, {MATERIAL_TYPE} AS material_type,
                CASE WHEN l.Return_Date > l.Due_Date THEN 'Returned Late'
                     ELSE 'Returned On Time' END AS loan_status
            FROM LOAN l JOIN MATERIAL m ON m.Catalog_ID = l.Catalog_ID
            {SUBTYPE_JOINS}
            WHERE l.Card_Number = %s AND l.Return_Date IS NOT NULL
            ORDER BY l.Checkout_Date DESC, l.Loan_ID DESC
            LIMIT %s OFFSET %s
        """, (card_number, PAGE_SIZE, history_paging["offset"]))
        history = cursor.fetchall()
    return {
        "name": f"{patron['F_Name']} {patron['L_Name']}", "first_name": patron["F_Name"],
        "max_loans": patron["Max_Loans"], "summary": summary,
        "current": current, "history": history, "history_paging": history_paging,
    }


def overdue_report(connection, raw_page):
    connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    with connection.cursor(dictionary=True) as cursor:
        today = database_today(cursor)
        cursor.execute(OVERDUE_COUNT_SQL, {"today": today})
        paging = pagination(raw_page, cursor.fetchone()["total"])
        cursor.execute(OVERDUE_ROWS_SQL, {"today": today, "limit": PAGE_SIZE, "offset": paging["offset"]})
        rows = cursor.fetchall()

        # Fetch all phones for the page in one query, without multiplying loan rows.
        cards = {row["Card_Number"]: [] for row in rows}
        if cards:
            placeholders = ", ".join(["%s"] * len(cards))
            cursor.execute(f"""
                SELECT Card_Number, Phone FROM PATRON_PHONE
                WHERE Card_Number IN ({placeholders}) ORDER BY Card_Number, Phone
            """, tuple(cards))
            for phone in cursor.fetchall():
                cards[phone["Card_Number"]].append(phone["Phone"])
    return {"rows": rows, "paging": paging, "phones": cards, "today": today}


def month_bounds(value):
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value):
        raise ValueError("Enter a valid month and year.")
    year, month = map(int, value.split("-"))
    if year < 1000 or (year, month) == (9999, 12):
        raise ValueError("Choose a month between January 1000 and November 9999.")
    start = date(year, month, 1)
    next_start = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return start, next_start


def top_borrowed_report(connection, value):
    with connection.cursor(dictionary=True) as cursor:
        if value is None:
            value = database_today(cursor).strftime("%Y-%m")
        try:
            start, next_start = month_bounds(value)
        except ValueError as error:
            return {"month": value, "error": str(error)}, 400
        cursor.execute(TOP_BORROWED_SQL, (start, next_start))
        rows = cursor.fetchall()
    return {"month": value, "selected_month": start.strftime("%B %Y"), "rows": rows}, 200


def genre_membership_report(connection, genre):
    connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
    with connection.cursor(dictionary=True) as cursor:
        cursor.execute("SELECT DISTINCT Genre FROM MATERIAL ORDER BY Genre")
        genres = [row["Genre"] for row in cursor.fetchall()]
        context = {"genres": genres, "genre": genre}
        if not genre:
            return context, 200
        if genre not in genres:
            return {**context, "error": "Select a valid genre."}, 400
        cursor.execute(GENRE_MEMBERSHIP_SQL, (genre,))
        rows = cursor.fetchall()
    return {**context, "rows": rows, "total": rows[0]["total"] if rows else 0}, 200
