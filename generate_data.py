
import random

from functools import partial

from db import MATERIAL_CREATION_TYPES, connect, material_creation
from material_titles import MATERIAL_COUNT, fictional_title, seed_number_for_title

# Step 1: Set random seed and connect to MySQL
SEED = 42
NUM_LOANS = 500000
random.seed(SEED)

print("Starting database connection...")

conn = connect()

print("Successfully connected to MySQL!")

cursor = conn.cursor()

# Seed loans use explicit IDs 1 through NUM_LOANS. Stop before seeding if
# application loans or a partial loan dataset are already present.
cursor.execute("SELECT Loan_ID FROM LOAN ORDER BY Loan_ID DESC LIMIT 1")
last_loan = cursor.fetchone()
if last_loan is not None and last_loan[0] != NUM_LOANS:
    cursor.close()
    conn.close()
    raise SystemExit("Existing LOAN records were preserved. Use the generator on a fresh database.")


# Step 2: Insert ZIP codes
zip_codes = [
    ("75080", "Richardson", "TX"),
    ("75081", "Richardson", "TX"),
    ("75082", "Richardson", "TX"),
    ("75001", "Addison", "TX"),
    ("75006", "Carrollton", "TX"),
    ("75024", "Plano", "TX"),
    ("75025", "Plano", "TX"),
    ("75034", "Frisco", "TX"),
    ("75201", "Dallas", "TX"),
    ("75202", "Dallas", "TX")
]

sql = """
INSERT INTO ZIP_INFO (Zip, City, State)
VALUES (%s, %s, %s)
ON DUPLICATE KEY UPDATE
    City = VALUES(City),
    State = VALUES(State)
"""

cursor.executemany(sql, zip_codes)
conn.commit()

print(f"ZIP_INFO: {len(zip_codes)} ZIP codes processed")


# Step 3: Insert membership rules
membership_rules = [
    ("Standard", 5, 14, 0.25),
    ("Premium", 10, 21, 0.15),
    ("Student", 7, 21, 0.10),
    ("Senior", 7, 21, 0.10),
    ("Faculty", 15, 30, 0.05)
]

sql = """
INSERT INTO MEMBERSHIP_RULES
(Membership_Type, Max_Loans, Loan_Period_Days, Daily_Fine_Rate)
VALUES (%s, %s, %s, %s)
ON DUPLICATE KEY UPDATE
    Max_Loans = VALUES(Max_Loans),
    Loan_Period_Days = VALUES(Loan_Period_Days),
    Daily_Fine_Rate = VALUES(Daily_Fine_Rate)
"""

cursor.executemany(sql, membership_rules)
conn.commit()

print(f"MEMBERSHIP_RULES: {len(membership_rules)} membership types processed")


# Step 4: Generate 100 staff members
first_names = [
    "Alex", "Jordan", "Taylor", "Morgan", "Sam",
    "Casey", "Jamie", "Riley", "Avery", "Cameron"
]

last_names = [
    "Smith", "Johnson", "Williams", "Brown", "Jones",
    "Garcia", "Miller", "Davis", "Wilson", "Patel"
]

job_titles = [
    "Librarian",
    "Library Assistant",
    "Library Technician",
    "Archivist",
    "Library Manager"
]

staff = []

for i in range(100):
    first = random.choice(first_names)
    last = random.choice(last_names)
    email = f"staff{i}@example.com"
    phone = f"555-{i:07d}"
    job = random.choice(job_titles)
    hire_date = "2024-01-01"

    staff.append((
        first, last, email, phone, job, hire_date
    ))

sql = """
INSERT INTO STAFF
(F_Name, L_Name, Email, Phone, Job_Title, Hire_Date)
VALUES (%s, %s, %s, %s, %s, %s)
ON DUPLICATE KEY UPDATE
    F_Name = VALUES(F_Name),
    L_Name = VALUES(L_Name),
    Phone = VALUES(Phone),
    Job_Title = VALUES(Job_Title),
    Hire_Date = VALUES(Hire_Date)
"""

cursor.executemany(sql, staff)
conn.commit()

print(f"STAFF: {len(staff)} staff members processed")


# Step 5: Generate 15,000 creators
NUM_CREATORS = 15000

creator_first_names = [
    "James", "Mary", "John", "Patricia", "Robert",
    "Jennifer", "Michael", "Linda", "David", "Elizabeth",
    "William", "Barbara", "Richard", "Susan", "Joseph",
    "Jessica", "Thomas", "Sarah", "Daniel", "Emily"
]

creator_last_names = [
    "Smith", "Johnson", "Williams", "Brown", "Jones",
    "Garcia", "Miller", "Davis", "Rodriguez", "Martinez",
    "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson",
    "Thomas", "Taylor", "Moore", "Jackson", "Martin"
]

creator_roles = [
    "author", "editor", "musician",
    "director", "producer", "researcher"
]

creators = []

for i in range(NUM_CREATORS):
    first = random.choice(creator_first_names)
    last = random.choice(creator_last_names)
    role = random.choice(creator_roles)

    # Unique name suffix prevents duplicate names
    name = f"{first} {last} ({i + 1})"

    biography = (
        f"{first} {last} is a {role} whose work "
        f"includes books, music, and digital media."
    )

    creators.append((
        i + 1,
        name,
        biography
    ))

sql = """
INSERT INTO CREATOR (Creator_ID, Name, Biography)
VALUES (%s, %s, %s)
ON DUPLICATE KEY UPDATE
    Name = VALUES(Name),
    Biography = VALUES(Biography)
"""

BATCH_SIZE = 1000

for start in range(0, len(creators), BATCH_SIZE):
    batch = creators[start:start + BATCH_SIZE]
    cursor.executemany(sql, batch)

conn.commit()

print(f"CREATOR: {len(creators):,} creators processed")


# Step 6: Generate 500 publishers
NUM_PUBLISHERS = 500

publisher_prefixes = [
    "North", "South", "East", "West", "Central",
    "Global", "American", "Modern", "Classic", "Premier",
    "Golden", "Silver", "Blue", "Green", "Red"
]

publisher_suffixes = [
    "Publishing", "Press", "Books", "Media",
    "Publications", "House", "Academic Press",
    "Digital Media", "Entertainment", "Studios"
]

publishers = []

for i in range(NUM_PUBLISHERS):
    prefix = random.choice(publisher_prefixes)
    suffix = random.choice(publisher_suffixes)

    # Unique publisher name
    name = f"{prefix} {suffix} {i + 1}"

    street = f"{random.randint(100, 9999)} Main Street"
    zip_code = random.choice(zip_codes)[0]

    phone = f"555-{i:07d}"
    website = f"https://publisher{i + 1}.example.com"

    publishers.append((
        name,
        street,
        zip_code,
        phone,
        website
    ))

sql = """
INSERT INTO PUBLISHER
(Name, Street, Zip, Phone, Website)
VALUES (%s, %s, %s, %s, %s)
"""

# Check existing publishers so rerunning doesn't add duplicates
cursor.execute("SELECT COUNT(*) FROM PUBLISHER")
existing_count = cursor.fetchone()[0]

if existing_count == 0:
    BATCH_SIZE = 100

    for start in range(0, len(publishers), BATCH_SIZE):
        batch = publishers[start:start + BATCH_SIZE]
        cursor.executemany(sql, batch)

    conn.commit()
    print(f"PUBLISHER: {len(publishers):,} publishers inserted")
else:
    print(
        f"PUBLISHER: skipped insertion "
        f"({existing_count:,} records already exist)"
    )


# Step 7: Generate 20,000 patrons
NUM_PATRONS = 20000

patron_first_names = [
    "James", "Mary", "John", "Patricia", "Robert",
    "Jennifer", "Michael", "Linda", "David", "Elizabeth",
    "William", "Barbara", "Richard", "Susan", "Joseph",
    "Jessica", "Thomas", "Sarah", "Daniel", "Emily"
]

patron_last_names = [
    "Smith", "Johnson", "Williams", "Brown", "Jones",
    "Garcia", "Miller", "Davis", "Rodriguez", "Martinez",
    "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson",
    "Thomas", "Taylor", "Moore", "Jackson", "Martin"
]

patron_zip_codes = [row[0] for row in zip_codes]
membership_types = [row[0] for row in membership_rules]

# Use a separate random generator for consistent patron data
patron_rng = random.Random(SEED + 7)

from datetime import date, timedelta

start_date = date(2020, 1, 1)
end_date = date(2026, 11, 18)
date_range = (end_date - start_date).days

sql = """
INSERT INTO PATRON
(F_Name, L_Name, Email, Street, Zip, Membership_Type, Join_Date)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON DUPLICATE KEY UPDATE
    F_Name = VALUES(F_Name),
    L_Name = VALUES(L_Name),
    Street = VALUES(Street),
    Zip = VALUES(Zip),
    Membership_Type = VALUES(Membership_Type),
    Join_Date = VALUES(Join_Date)
"""

BATCH_SIZE = 1000
batch = []

for i in range(NUM_PATRONS):
    first = patron_rng.choice(patron_first_names)
    last = patron_rng.choice(patron_last_names)

    # Unique email for every patron
    email = f"patron{i + 1}@example.com"

    street_number = patron_rng.randint(100, 9999)
    street_name = patron_rng.choice([
        "Main Street", "Oak Avenue", "Maple Drive",
        "Elm Street", "Pine Road", "Cedar Lane",
        "Park Boulevard", "Lake Drive"
    ])

    street = f"{street_number} {street_name}"
    zip_code = patron_rng.choice(patron_zip_codes)

    membership = patron_rng.choices(
        membership_types,
        weights=[50, 15, 20, 10, 5],
        k=1
    )[0]

    join_date = start_date + timedelta(
        days=patron_rng.randint(0, date_range)
    )

    batch.append((
        first,
        last,
        email,
        street,
        zip_code,
        membership,
        join_date
    ))

    # Insert in batches of 1,000
    if len(batch) == BATCH_SIZE:
        cursor.executemany(sql, batch)
        conn.commit()
        batch.clear()

# Insert any remaining records
if batch:
    cursor.executemany(sql, batch)
    conn.commit()

print(f"PATRON: {NUM_PATRONS:,} patrons processed")


# Step 8: Generate sections and shelves

# Create library sections and assign floors
sections = [
    ("Fiction", 1),
    ("Non-Fiction", 1),
    ("Science", 2),
    ("Technology", 2),
    ("History", 2),
    ("Biography", 2),
    ("Children", 1),
    ("Young Adult", 1),
    ("Reference", 3),
    ("Arts", 3),
    ("Music", 3),
    ("Movies", 3)
]

sql = """
INSERT INTO SECTION_FLOOR (Section, Floor)
VALUES (%s, %s)
ON DUPLICATE KEY UPDATE
    Floor = VALUES(Floor)
"""

cursor.executemany(sql, sections)
conn.commit()

print(f"SECTION_FLOOR: {len(sections)} sections processed")


# Generate 20 shelves per section
NUM_SHELVES_PER_SECTION = 20

shelves = []

for section, floor in sections:
    for shelf_num in range(1, NUM_SHELVES_PER_SECTION + 1):
        location = f"Floor {floor}, {section}, Shelf {shelf_num}"

        shelves.append((
            location,
            section
        ))

# Check whether shelves have already been generated
cursor.execute("""
    SELECT COUNT(*)
    FROM SHELF
    WHERE Location_Desc LIKE 'Floor %, %, Shelf %'
""")

existing_shelves = cursor.fetchone()[0]

if existing_shelves == 0:
    sql = """
    INSERT INTO SHELF (Location_Desc, Section)
    VALUES (%s, %s)
    """

    cursor.executemany(sql, shelves)
    conn.commit()

    print(f"SHELF: {len(shelves)} shelves inserted")
else:
    print(
        f"SHELF: skipped insertion "
        f"({existing_shelves} generated shelves already exist)"
    )


# Step 9: Generate 50,000 materials and subtypes

NUM_MATERIALS = MATERIAL_COUNT
BATCH_SIZE = 1000

# Separate random generator for reproducibility
material_rng = random.Random(SEED + 9)

genres = [
    "Fiction", "Mystery", "Science Fiction",
    "Fantasy", "History", "Biography",
    "Science", "Technology", "Education",
    "Drama", "Comedy", "Documentary"
]

languages = [
    "English", "Spanish", "French",
    "German", "Hindi", "Chinese"
]

# Retrieve actual publisher IDs
cursor.execute("SELECT Publisher_ID FROM PUBLISHER ORDER BY Publisher_ID")
publisher_ids = [row[0] for row in cursor.fetchall()]

if not publisher_ids:
    raise RuntimeError("No publishers found. Run Step 6 first.")

# Keep the fixed-seed subtype order for both legacy and renamed materials.
material_types = (
    ["BOOK"] * 25000
    + ["CD"] * 5000
    + ["DVD"] * 5000
    + ["E_BOOK"] * 10000
    + ["STREAMING"] * 5000
)

# Shuffle to mix physical and digital materials
material_rng.shuffle(material_types)

# Recognize both legacy placeholders and the reversible fictional titles.
cursor.execute("SELECT Catalog_ID, Genre, Title FROM MATERIAL")
existing_materials = {}
for catalog_id, genre, title in cursor.fetchall():
    seed_number = seed_number_for_title(title, genre)
    if seed_number is not None:
        if seed_number in existing_materials:
            raise RuntimeError(f"Duplicate generated material number {seed_number}.")
        existing_materials[seed_number] = catalog_id

# End the read transaction before opening the first write batch.
conn.rollback()


def seed_material_details(material_type, catalog_id):
    if material_type == "BOOK":
        return (
            f"978{catalog_id:010d}",
            material_rng.randint(100, 900),
            material_rng.choice(["Hardcover", "Paperback"]),
        )
    if material_type == "CD":
        return material_rng.randint(5, 25), material_rng.randint(30, 120)
    if material_type == "DVD":
        return (
            material_rng.randint(60, 240),
            material_rng.choice(["G", "PG", "PG-13", "R", "NR"]),
            material_rng.randint(1, 6),
        )
    if material_type == "E_BOOK":
        return (
            material_rng.choice(["PDF", "EPUB", "MOBI"]),
            round(material_rng.uniform(1.0, 50.0), 2),
            material_rng.randint(1, 20),
        )
    return (
        f"https://stream.example.com/{catalog_id}",
        "2028-12-31",
        material_rng.randint(1, 50),
    )


new_materials = 0

for start in range(0, NUM_MATERIALS, BATCH_SIZE):
    end = min(start + BATCH_SIZE, NUM_MATERIALS)
    with material_creation(conn) as create:
        for i in range(start, end):
            material_type = material_types[i]
            seed_number = i + 1
            catalog_id = existing_materials.get(seed_number)
            if catalog_id is not None:
                # Preserve existing catalog rows and advance the seeded detail RNG.
                seed_material_details(material_type, catalog_id)
                continue

            genre = material_rng.choice(genres)
            title = fictional_title(seed_number, genre)
            language = material_rng.choices(languages, weights=[70, 12, 5, 4, 5, 4], k=1)[0]
            pub_year = material_rng.randint(1980, 2026)
            publisher_id = material_rng.choice(publisher_ids)
            category, _ = MATERIAL_CREATION_TYPES[material_type]
            create(
                category, material_type, (title, pub_year, genre, language, publisher_id),
                partial(seed_material_details, material_type),
            )
            new_materials += 1
    print(f"Processed {end:,} / {NUM_MATERIALS:,} materials")

print(f"MATERIAL: {new_materials:,} new materials inserted")


# Step 10: Generate 100,000 physical copies
NUM_COPIES = 100000
BATCH_SIZE = 1000

copy_rng = random.Random(SEED + 10)

# Get actual physical material IDs
cursor.execute("""
    SELECT Catalog_ID
    FROM PHYSICAL_MATERIAL
    ORDER BY Catalog_ID
""")
physical_ids = [row[0] for row in cursor.fetchall()]

# Get actual shelf IDs
cursor.execute("""
    SELECT Shelf_ID
    FROM SHELF
    ORDER BY Shelf_ID
""")
shelf_ids = [row[0] for row in cursor.fetchall()]

if not physical_ids or not shelf_ids:
    raise RuntimeError(
        "Physical materials or shelves are missing."
    )

# Track the next copy number for each material
cursor.execute("""
    SELECT Catalog_ID, MAX(Copy_Number)
    FROM COPY
    GROUP BY Catalog_ID
""")

next_copy_number = {
    catalog_id: max_number + 1
    for catalog_id, max_number in cursor.fetchall()
}

# Check how many copies already exist
cursor.execute("SELECT COUNT(*) FROM COPY")
existing_count = cursor.fetchone()[0]

copies_to_generate = max(0, NUM_COPIES - existing_count)

sql = """
INSERT INTO COPY
(Catalog_ID, Copy_Number, Status,
 Acquisition_Date, `Condition`, Shelf_ID)
VALUES (%s, %s, %s, %s, %s, %s)
"""

# Checked Out is assigned only after an active loan is created.
statuses = ["Available", "Lost", "Damaged"]
status_weights = [95, 3, 2]

conditions = [
    "New",
    "Good",
    "Fair",
    "Poor"
]

from datetime import date, timedelta

start_date = date(2015, 1, 1)
end_date = date(2026, 11, 18)
date_range = (end_date - start_date).days

batch = []

for i in range(copies_to_generate):

    # Cycle through physical materials
    catalog_id = physical_ids[i % len(physical_ids)]

    copy_number = next_copy_number.get(catalog_id, 1)
    next_copy_number[catalog_id] = copy_number + 1

    status = copy_rng.choices(
        statuses,
        weights=status_weights,
        k=1
    )[0]

    condition = copy_rng.choice(conditions)
    shelf_id = copy_rng.choice(shelf_ids)

    acquisition_date = start_date + timedelta(
        days=copy_rng.randint(0, date_range)
    )

    batch.append((
        catalog_id,
        copy_number,
        status,
        acquisition_date,
        condition,
        shelf_id
    ))

    if len(batch) == BATCH_SIZE:
        cursor.executemany(sql, batch)
        conn.commit()
        batch.clear()

if batch:
    cursor.executemany(sql, batch)
    conn.commit()

print(
    f"COPY: {copies_to_generate:,} new copies inserted"
)


# Step 11: Generate CREATED_BY relationships

creator_link_rng = random.Random(SEED + 11)
BATCH_SIZE = 1000

# Retrieve actual material and creator IDs
cursor.execute("""
    SELECT Catalog_ID
    FROM MATERIAL
    ORDER BY Catalog_ID
""")
material_ids = [row[0] for row in cursor.fetchall()]

cursor.execute("""
    SELECT Creator_ID
    FROM CREATOR
    ORDER BY Creator_ID
""")
creator_ids = [row[0] for row in cursor.fetchall()]

if not material_ids or not creator_ids:
    raise RuntimeError("Materials or creators are missing.")

cursor.execute("SELECT COUNT(*) FROM CREATED_BY")
existing_count = cursor.fetchone()[0]

if existing_count > 0:
    print(
        f"CREATED_BY: skipped insertion "
        f"({existing_count:,} relationships already exist)"
    )
else:
    sql = """
    INSERT INTO CREATED_BY
    (Catalog_ID, Creator_ID, Role)
    VALUES (%s, %s, %s)
    """

    roles = [
        "Author", "Editor", "Director",
        "Producer", "Musician", "Contributor"
    ]
    creator_counts = [1, 2, 3][:min(3, len(creator_ids))]
    creator_weights = [70, 25, 5][:len(creator_counts)]

    batch = []
    new_links = 0

    for catalog_id in material_ids:
        num_creators = creator_link_rng.choices(
            creator_counts,
            weights=creator_weights,
            k=1
        )[0]
        selected_creators = creator_link_rng.sample(
            creator_ids, num_creators
        )

        for creator_id in selected_creators:
            batch.append((
                catalog_id,
                creator_id,
                creator_link_rng.choice(roles)
            ))
            new_links += 1

            if len(batch) >= BATCH_SIZE:
                cursor.executemany(sql, batch)
                conn.commit()
                batch.clear()

    if batch:
        cursor.executemany(sql, batch)
        conn.commit()

    print(f"CREATED_BY: {new_links:,} relationships inserted")


# Step 12: Generate PATRON_PHONE records

phone_rng = random.Random(SEED + 12)
BATCH_SIZE = 1000

# Generate synthetic phone numbers only for the fixed-seed patrons.
seed_patron_emails = {f"patron{i + 1}@example.com" for i in range(NUM_PATRONS)}
cursor.execute("SELECT Card_Number, Email FROM PATRON ORDER BY Card_Number")
patron_ids = [
    card_number for card_number, email in cursor.fetchall()
    if email.lower() in seed_patron_emails
]

if not patron_ids:
    raise RuntimeError("No patrons found. Run Step 7 first.")

# Retrieve existing phone relationships
cursor.execute("""
    SELECT Card_Number, Phone
    FROM PATRON_PHONE
""")

existing_phones = set(cursor.fetchall())

sql = """
INSERT INTO PATRON_PHONE (Card_Number, Phone)
VALUES (%s, %s)
"""

batch = []
new_phones = 0

for i, patron_id in enumerate(patron_ids):

    # Every patron receives one phone number
    phone1 = f"972-{i // 10000:03d}-{i % 10000:04d}"

    phone_numbers = [phone1]

    # Approximately 20% receive a second number
    if phone_rng.random() < 0.20:
        phone2 = f"469-{i // 10000:03d}-{i % 10000:04d}"
        phone_numbers.append(phone2)

    for phone in phone_numbers:
        key = (patron_id, phone)

        if key in existing_phones:
            continue

        batch.append(key)
        existing_phones.add(key)
        new_phones += 1

        if len(batch) >= BATCH_SIZE:
            cursor.executemany(sql, batch)
            conn.commit()
            batch.clear()

if batch:
    cursor.executemany(sql, batch)
    conn.commit()

print(f"PATRON_PHONE: {new_phones:,} new phone records inserted")


# Step 13: Generate 500,000 valid, popularity-weighted loans

from bisect import bisect_right
from datetime import date, timedelta
from math import ceil

BATCH_SIZE = 5000
# Allow memberships to accumulate before the first historical checkouts.
HISTORY_START = date(2020, 5, 1)
# The fixed snapshot date keeps the seed independent of the machine clock.
LOAN_REFERENCE_DATE = date(2026, 11, 18)
LOAN_CYCLE_DAYS = 38
MAX_LATE_DAYS = 7
CURRENTLY_OVERDUE_LOANS = NUM_LOANS * 5 // 100
ACTIVE_NOT_OVERDUE_LOANS = NUM_LOANS * 1 // 100
HISTORICAL_LATE_RATE = 0.05
ZIPF_EXPONENT = 1.0
loan_rng = random.Random(SEED + 13)


def validate_loan_data():
    failures = []

    cursor.execute("SELECT COUNT(*) FROM LOAN")
    total_loans = cursor.fetchone()[0]
    if total_loans != NUM_LOANS:
        failures.append(
            f"row count is {total_loans:,}, expected {NUM_LOANS:,}"
        )

    cursor.execute("""
        SELECT
            SUM(p.Card_Number IS NULL OR l.Checkout_Date < p.Join_Date),
            SUM(mr.Membership_Type IS NULL
                OR l.Due_Date <> DATE_ADD(
                    l.Checkout_Date,
                    INTERVAL mr.Loan_Period_Days DAY
                )),
            SUM(c.Catalog_ID IS NULL OR l.Checkout_Date < c.Acquisition_Date),
            SUM(pm.Catalog_ID IS NULL),
            SUM(l.Due_Date <= l.Checkout_Date),
            SUM(l.Return_Date IS NOT NULL
                AND l.Return_Date < l.Checkout_Date),
            SUM(l.Checkout_Date > %s
                OR (l.Return_Date IS NOT NULL AND l.Due_Date > %s)
                OR (l.Return_Date IS NOT NULL AND l.Return_Date > %s))
        FROM LOAN l
        LEFT JOIN PATRON p
          ON p.Card_Number = l.Card_Number
        LEFT JOIN MEMBERSHIP_RULES mr
          ON mr.Membership_Type = p.Membership_Type
        LEFT JOIN COPY c
          ON c.Catalog_ID = l.Catalog_ID
         AND c.Copy_Number = l.Copy_Number
        LEFT JOIN PHYSICAL_MATERIAL pm
          ON pm.Catalog_ID = c.Catalog_ID
    """, (LOAN_REFERENCE_DATE, LOAN_REFERENCE_DATE, LOAN_REFERENCE_DATE))
    (
        invalid_membership_dates,
        invalid_loan_periods,
        invalid_acquisition_dates,
        invalid_physical_materials,
        invalid_due_dates,
        invalid_return_dates,
        future_dates
    ) = cursor.fetchone()

    date_checks = (
        ("patron membership dates", invalid_membership_dates),
        ("membership loan periods", invalid_loan_periods),
        ("copy acquisition dates", invalid_acquisition_dates),
        ("physical material/copy references", invalid_physical_materials),
        ("due dates", invalid_due_dates),
        ("return dates", invalid_return_dates),
        (f"dates after {LOAN_REFERENCE_DATE}", future_dates)
    )
    failures.extend(
        f"{label}: {count:,} violations"
        for label, count in date_checks
        if count
    )

    cursor.execute("""
        WITH ordered_loans AS (
            SELECT
                Checkout_Date,
                MAX(COALESCE(Return_Date, '9999-12-31')) OVER (
                    PARTITION BY Catalog_ID, Copy_Number
                    ORDER BY Checkout_Date, Loan_ID
                    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                ) AS Latest_Previous_Return
            FROM LOAN
        )
        SELECT COUNT(*)
        FROM ordered_loans
        WHERE Checkout_Date <= Latest_Previous_Return
    """)
    overlapping_loans = cursor.fetchone()[0]
    if overlapping_loans:
        failures.append(
            f"overlapping copy loan periods: {overlapping_loans:,}"
        )

    cursor.execute("""
        SELECT COUNT(*)
        FROM LOAN l
        JOIN PATRON p
          ON p.Card_Number = l.Card_Number
        JOIN MEMBERSHIP_RULES mr
          ON mr.Membership_Type = p.Membership_Type
        WHERE l.Fine_Amount <> CASE
            WHEN l.Return_Date > l.Due_Date
                THEN DATEDIFF(l.Return_Date, l.Due_Date)
                     * mr.Daily_Fine_Rate
            ELSE 0.00
        END
    """)
    inconsistent_fines = cursor.fetchone()[0]
    if inconsistent_fines:
        failures.append(
            f"inconsistent fine amounts: {inconsistent_fines:,}"
        )

    cursor.execute("""
        SELECT
            SUM(Return_Date > Due_Date),
            SUM(Return_Date IS NOT NULL),
            SUM(Return_Date IS NULL),
            SUM(Return_Date IS NULL AND Due_Date < %s)
        FROM LOAN
    """, (LOAN_REFERENCE_DATE,))
    late_count, returned_count, active_count, overdue_count = (
        count or 0 for count in cursor.fetchone()
    )
    active_not_overdue = active_count - overdue_count
    for label, actual, expected in (
        ("currently overdue loans", overdue_count, CURRENTLY_OVERDUE_LOANS),
        ("active loans not overdue", active_not_overdue, ACTIVE_NOT_OVERDUE_LOANS),
    ):
        if actual != expected:
            failures.append(f"{label}: {actual:,}, expected {expected:,}")

    cursor.execute("""
        SELECT COUNT(*)
        FROM COPY c
        LEFT JOIN (
            SELECT Catalog_ID, Copy_Number, COUNT(*) AS Active_Count
            FROM LOAN
            WHERE Return_Date IS NULL
            GROUP BY Catalog_ID, Copy_Number
        ) a USING (Catalog_ID, Copy_Number)
        WHERE (c.Status = 'Checked Out') <> (a.Active_Count IS NOT NULL)
           OR a.Active_Count > 1
    """)
    copy_mismatches = cursor.fetchone()[0]
    if copy_mismatches:
        failures.append(f"copy status/active loan mismatches: {copy_mismatches:,}")

    cursor.execute("""
        WITH loan_events AS (
            SELECT Card_Number, Checkout_Date AS Event_Date, 1 AS Change_Count
            FROM LOAN
            UNION ALL
            SELECT Card_Number, DATE_ADD(Return_Date, INTERVAL 1 DAY), -1
            FROM LOAN
            WHERE Return_Date IS NOT NULL
        ),
        daily_changes AS (
            SELECT Card_Number, Event_Date, SUM(Change_Count) AS Change_Count
            FROM loan_events
            GROUP BY Card_Number, Event_Date
        ),
        concurrent_loans AS (
            SELECT Card_Number, Event_Date, SUM(Change_Count) OVER (
                PARTITION BY Card_Number ORDER BY Event_Date ROWS UNBOUNDED PRECEDING
            ) AS Concurrent_Count
            FROM daily_changes
        )
        SELECT COUNT(DISTINCT c.Card_Number)
        FROM concurrent_loans c
        JOIN PATRON p USING (Card_Number)
        JOIN MEMBERSHIP_RULES mr USING (Membership_Type)
        WHERE c.Concurrent_Count > mr.Max_Loans
    """)
    patrons_over_limit = cursor.fetchone()[0]
    if patrons_over_limit:
        failures.append(f"patrons over their loan limit on any day: {patrons_over_limit:,}")
    late_percentage = (
        late_count / returned_count
        if returned_count
        else 0.0
    )
    if not 0.04 <= late_percentage <= 0.06:
        failures.append(
            f"late-return percentage is {late_percentage * 100:.2f}%, "
            "expected 4% to 6%"
        )

    cursor.execute("""
        SELECT pm.Catalog_ID, COUNT(l.Loan_ID) AS Loan_Count
        FROM PHYSICAL_MATERIAL pm
        JOIN COPY c
          ON c.Catalog_ID = pm.Catalog_ID
        LEFT JOIN LOAN l
          ON l.Catalog_ID = c.Catalog_ID
         AND l.Copy_Number = c.Copy_Number
        GROUP BY pm.Catalog_ID
        ORDER BY Loan_Count DESC, pm.Catalog_ID
    """)
    material_counts = cursor.fetchall()
    top_material_count = max(1, ceil(len(material_counts) * 0.01))
    top_share = (
        sum(row[1] for row in material_counts[:top_material_count])
        / total_loans
        if total_loans
        else 0.0
    )
    if top_share < 0.10:
        failures.append(
            f"top 1% of physical materials account for "
            f"{top_share * 100:.2f}% of loans, expected at least 10%"
        )

    return failures, {
        "total_loans": total_loans,
        "late_percentage": late_percentage,
        "late_count": late_count,
        "returned_count": returned_count,
        "active_count": active_count,
        "overdue_count": overdue_count,
        "active_not_overdue": active_not_overdue,
        "copy_mismatches": copy_mismatches,
        "patrons_over_limit": patrons_over_limit,
        "top_share": top_share,
    }


loan_failures, loan_metrics = validate_loan_data()

if not loan_failures:
    print("LOAN: existing dataset passed validation. Skipping rebuild.")
else:
    if loan_metrics["total_loans"]:
        raise RuntimeError(
            "Existing LOAN records failed seed validation and were preserved. "
            "Only run the generator to initialize a fresh database."
        )
    print("LOAN: initial load required:")
    for failure in loan_failures:
        print(f"  - {failure}")

    cursor.execute("""
        SELECT
            p.Card_Number,
            p.Join_Date,
            mr.Daily_Fine_Rate,
            mr.Loan_Period_Days,
            mr.Max_Loans
        FROM PATRON p
        JOIN MEMBERSHIP_RULES mr
          ON mr.Membership_Type = p.Membership_Type
        ORDER BY p.Join_Date, p.Card_Number
    """)
    patrons = cursor.fetchall()

    cursor.execute("""
        SELECT Employee_ID
        FROM STAFF
        ORDER BY Employee_ID
    """)
    staff_ids = [row[0] for row in cursor.fetchall()]

    cursor.execute("""
        SELECT
            c.Catalog_ID,
            c.Copy_Number,
            c.Acquisition_Date,
            c.Status
        FROM COPY c
        JOIN PHYSICAL_MATERIAL pm
          ON pm.Catalog_ID = c.Catalog_ID
        ORDER BY c.Catalog_ID, c.Copy_Number
    """)
    physical_copies = cursor.fetchall()

    if not patrons or not staff_ids or not physical_copies:
        raise RuntimeError("Missing patrons, staff, or physical copies.")

    max_loan_days = max(period for _, _, _, period, _ in patrons) + MAX_LATE_DAYS
    if max_loan_days >= LOAN_CYCLE_DAYS:
        raise RuntimeError("Loan periods and late returns must fit within the copy loan cycle.")

    patron_join_dates = [row[1] for row in patrons]
    first_patron_join_date = min(patron_join_dates)
    latest_checkout_date = LOAN_REFERENCE_DATE - timedelta(days=max_loan_days)
    copy_rows = []
    copies_by_material = {}

    for copy_position, (catalog_id, copy_number, acquisition_date, status) in enumerate(physical_copies):
        # Copies acquired before the history window start on different days.
        first_slot_date = HISTORY_START + timedelta(days=copy_position % LOAN_CYCLE_DAYS)
        first_checkout = max(
            first_slot_date,
            acquisition_date,
            first_patron_join_date
        )
        if first_checkout > latest_checkout_date:
            continue

        capacity = (
            (latest_checkout_date - first_checkout).days
            // LOAN_CYCLE_DAYS
        ) + 1
        copy_index = len(copy_rows)
        copy_rows.append((
            catalog_id,
            copy_number,
            first_checkout,
            capacity,
            status
        ))
        copies_by_material.setdefault(catalog_id, []).append(copy_index)

    if not copy_rows:
        raise RuntimeError(
            "No physical copies can be loaned in the configured date range."
        )

    materials = list(copies_by_material)
    loan_rng.shuffle(materials)
    material_capacities = [
        sum(copy_rows[index][3] for index in copies_by_material[catalog_id])
        for catalog_id in materials
    ]
    if sum(material_capacities) < NUM_LOANS:
        raise RuntimeError(
            f"Physical lending capacity is {sum(material_capacities):,}, "
            f"below the {NUM_LOANS:,}-loan target."
        )

    zipf_weights = [
        1.0 / (rank ** ZIPF_EXPONENT)
        for rank in range(1, len(materials) + 1)
    ]
    material_order = sorted(
        range(len(materials)),
        key=lambda index: (
            material_capacities[index] / zipf_weights[index],
            index
        )
    )
    material_quotas = [0] * len(materials)
    active_weight = sum(zipf_weights)
    remaining_loans = NUM_LOANS
    active_start = 0

    while active_start < len(material_order):
        index = material_order[active_start]
        proportional_level = remaining_loans / active_weight
        capacity_ratio = (
            material_capacities[index] / zipf_weights[index]
        )
        if capacity_ratio >= proportional_level:
            break
        material_quotas[index] = material_capacities[index]
        remaining_loans -= material_capacities[index]
        active_weight -= zipf_weights[index]
        active_start += 1

    fractional_quotas = []
    for index in material_order[active_start:]:
        ideal_quota = remaining_loans * zipf_weights[index] / active_weight
        base_quota = min(
            material_capacities[index],
            int(ideal_quota)
        )
        material_quotas[index] = base_quota
        fractional_quotas.append((ideal_quota - base_quota, index))

    unassigned_loans = NUM_LOANS - sum(material_quotas)
    for _, index in sorted(
        fractional_quotas,
        key=lambda item: (-item[0], item[1])
    ):
        if not unassigned_loans:
            break
        if material_quotas[index] < material_capacities[index]:
            material_quotas[index] += 1
            unassigned_loans -= 1

    if unassigned_loans:
        raise RuntimeError(
            f"Could not allocate {unassigned_loans:,} loans within copy limits."
        )

    copy_quotas = [0] * len(copy_rows)
    for material_index, catalog_id in enumerate(materials):
        quota = material_quotas[material_index]
        material_copy_indexes = copies_by_material[catalog_id]
        total_capacity = material_capacities[material_index]
        remainders = []

        for copy_index in material_copy_indexes:
            capacity = copy_rows[copy_index][3]
            numerator = quota * capacity
            copy_quotas[copy_index] = numerator // total_capacity
            remainders.append((numerator % total_capacity, copy_index))

        unassigned = quota - sum(
            copy_quotas[index] for index in material_copy_indexes
        )
        for _, copy_index in sorted(
            remainders,
            key=lambda item: (-item[0], item[1])
        ):
            if not unassigned:
                break
            if copy_quotas[copy_index] < copy_rows[copy_index][3]:
                copy_quotas[copy_index] += 1
                unassigned -= 1

        if unassigned:
            raise RuntimeError(
                f"Could not distribute material {catalog_id}'s loan quota."
            )

    if sum(copy_quotas) != NUM_LOANS:
        raise RuntimeError("Internal loan allocation did not reach 500,000.")

    top_material_count = max(1, ceil(len(materials) * 0.01))
    top_loan_count = sum(
        sorted(material_quotas, reverse=True)[:top_material_count]
    )
    planned_top_share = top_loan_count / NUM_LOANS
    print(
        f"Planned top 1% popularity share: "
        f"{planned_top_share * 100:.2f}%"
    )
    if planned_top_share < 0.10:
        raise RuntimeError(
            "Zipf allocation cannot reach the required "
            "10% popularity threshold with current copy capacities."
        )

    # Make the final loan on selected lendable copies active without changing
    # any title's Zipf quota. Earlier loans end before the active window.
    active_rng = random.Random(SEED + 130)
    active_candidates = [
        index for index, quota in enumerate(copy_quotas)
        if quota and copy_rows[index][4] == "Available"
    ]
    active_target = CURRENTLY_OVERDUE_LOANS + ACTIVE_NOT_OVERDUE_LOANS
    if len(active_candidates) < active_target:
        raise RuntimeError("Too few lendable copies for the active loan target.")
    active_indices = active_rng.sample(active_candidates, active_target)
    active_copies = set(active_indices)
    overdue_copies = set(active_indices[:CURRENTLY_OVERDUE_LOANS])

    # Each candidate joined before the earliest possible active checkout.
    active_patrons = [
        (patron_id, period, limit)
        for patron_id, join_date, _, period, limit in patrons
        if join_date <= latest_checkout_date
    ]
    if sum(limit for _, _, limit in active_patrons) < active_target:
        raise RuntimeError("Too few eligible patron loan slots for the active loans.")

    # Count a returned loan through its return day because dates have no time
    # component. Reserve the active intervals before assigning historical loans.
    snapshot_days = (LOAN_REFERENCE_DATE - HISTORY_START).days + 1
    patron_calendars = {}
    patron_options = {}
    for index, (_, _, rate, period, _) in enumerate(patrons):
        patron_options.setdefault((rate, period), []).append(index)

    def reserve_patron_days(patron_id, limit, start, end):
        calendar = patron_calendars.get(patron_id)
        if calendar is None:
            calendar = patron_calendars[patron_id] = bytearray(snapshot_days)
        if max(calendar[start:end]) >= limit:
            return False
        for day in range(start, end):
            calendar[day] += 1
        return True

    patron_limits = {patron_id: limit for patron_id, _, _, _, limit in patrons}
    active_loans = {}
    for copy_index in sorted(active_copies):
        patron_index = active_rng.randrange(len(active_patrons))
        patron_id, loan_period, remaining = active_patrons[patron_index]
        if remaining == 1:
            active_patrons[patron_index] = active_patrons[-1]
            active_patrons.pop()
        else:
            active_patrons[patron_index] = (patron_id, loan_period, remaining - 1)

        if copy_index in overdue_copies:
            due_date = LOAN_REFERENCE_DATE - timedelta(days=active_rng.randint(1, MAX_LATE_DAYS))
            checkout_date = due_date - timedelta(days=loan_period)
        else:
            checkout_date = LOAN_REFERENCE_DATE - timedelta(days=active_rng.randrange(loan_period))
            due_date = checkout_date + timedelta(days=loan_period)

        start_day = (checkout_date - HISTORY_START).days
        if not reserve_patron_days(patron_id, patron_limits[patron_id], start_day, snapshot_days):
            raise RuntimeError(f"Exceeded the active loan limit for patron {patron_id}.")
        active_loans[copy_index] = (checkout_date, due_date, patron_id)

    reassignment_rng = random.Random(SEED + 131)

    insert_sql = """
    INSERT INTO LOAN
    (Loan_ID, Checkout_Date, Due_Date, Return_Date,
     Fine_Amount, Employee_ID, Card_Number,
     Catalog_ID, Copy_Number)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    batch = []
    loan_id = 1

    try:
        conn.commit()
        conn.start_transaction()

        for copy_index, loan_count in enumerate(copy_quotas):
            if not loan_count:
                continue

            (
                catalog_id,
                copy_number,
                first_checkout,
                capacity,
                _,
            ) = copy_rows[copy_index]
            loan_slots = sorted(
                loan_rng.sample(range(capacity), loan_count)
            )
            for loan_slot in loan_slots:
                if copy_index in active_loans and loan_slot == loan_slots[-1]:
                    checkout_date, due_date, patron_id = active_loans[copy_index]
                    return_date = None
                    fine_amount = 0  # Accrued fines are calculated by the app until return.
                else:
                    checkout_date = first_checkout + timedelta(
                        days=loan_slot * LOAN_CYCLE_DAYS
                    )
                    eligible_patron_count = bisect_right(patron_join_dates, checkout_date)
                    patron_index = loan_rng.randrange(eligible_patron_count)
                    patron_id, _, fine_rate, loan_period, loan_limit = patrons[patron_index]
                    due_date = checkout_date + timedelta(days=loan_period)

                    if loan_rng.random() < HISTORICAL_LATE_RATE:
                        late_days = loan_rng.randint(1, MAX_LATE_DAYS)
                        return_date = due_date + timedelta(days=late_days)
                        fine_amount = late_days * fine_rate
                    else:
                        return_date = checkout_date + timedelta(
                            days=loan_rng.randint(1, max(1, loan_period - 1))
                        )
                        fine_amount = 0

                    start_day = (checkout_date - HISTORY_START).days
                    end_day = (return_date - HISTORY_START).days + 1
                    if not reserve_patron_days(patron_id, loan_limit, start_day, end_day):
                        # Keep the dates and fine by choosing a patron with matching rules.
                        options = patron_options[fine_rate, loan_period]
                        eligible_options = bisect_right(options, eligible_patron_count - 1)
                        first_option = reassignment_rng.randrange(eligible_options)
                        for offset in range(eligible_options):
                            option = options[(first_option + offset) % eligible_options]
                            candidate_id, _, _, _, candidate_limit = patrons[option]
                            if reserve_patron_days(candidate_id, candidate_limit, start_day, end_day):
                                patron_id = candidate_id
                                break
                        else:
                            raise RuntimeError(f"No patron has capacity for the loan on {checkout_date}.")

                staff_id = loan_rng.choice(staff_ids)

                batch.append((
                    loan_id,
                    checkout_date,
                    due_date,
                    return_date,
                    fine_amount,
                    staff_id,
                    patron_id,
                    catalog_id,
                    copy_number
                ))
                loan_id += 1

                if len(batch) >= BATCH_SIZE:
                    cursor.executemany(insert_sql, batch)
                    batch.clear()

        if batch:
            cursor.executemany(insert_sql, batch)

        cursor.execute("""
            UPDATE COPY c
            JOIN LOAN l USING (Catalog_ID, Copy_Number)
            SET c.Status = 'Checked Out'
            WHERE l.Return_Date IS NULL AND c.Status = 'Available'
        """)
        loan_failures, loan_metrics = validate_loan_data()
        if loan_failures:
            raise RuntimeError(
                "Generated LOAN data failed validation: " + "; ".join(loan_failures)
            )

        conn.commit()
    except BaseException:
        conn.rollback()
        raise

    print(f"LOAN: inserted {NUM_LOANS:,} rows")

overdue_percentage = 100 * loan_metrics["overdue_count"] / loan_metrics["total_loans"]
print(f"Loan snapshot as of {LOAN_REFERENCE_DATE}:")
print(f"Returned loans: {loan_metrics['returned_count']:,}")
print(f"Active loans: {loan_metrics['active_count']:,}")
print(f"Currently overdue: {loan_metrics['overdue_count']:,} ({overdue_percentage:.2f}% of all loans)")
print(f"Active and not overdue: {loan_metrics['active_not_overdue']:,}")
print(
    f"Historical late returns: {loan_metrics['late_count']:,} "
    f"({loan_metrics['late_percentage'] * 100:.2f}% of returned loans)"
)
print(f"Copy status/active loan mismatches: {loan_metrics['copy_mismatches']:,}")
print(f"Patrons over their loan limit on any day: {loan_metrics['patrons_over_limit']:,}")
print(f"Top 1% of physical materials account for {loan_metrics['top_share'] * 100:.2f}% of loans")


# Step 14: Generate 50,000 reservations

NUM_RESERVATIONS = 50000
BATCH_SIZE = 1000
reserve_rng = random.Random(SEED + 14)
RESERVATION_ZIPF_EXPONENT = 1.0
RESERVATION_END_DATE = date(2026, 11, 18)

# Retrieve patrons and their join dates
cursor.execute("""
    SELECT Card_Number, Join_Date
    FROM PATRON
    WHERE Join_Date <= %s
    ORDER BY Card_Number
""", (RESERVATION_END_DATE,))
patrons = cursor.fetchall()

# Rank all titles by loan popularity, then use a Zipf weight for reservations.
cursor.execute("""
    SELECT m.Catalog_ID, COUNT(l.Loan_ID) AS Loan_Count
    FROM MATERIAL m
    LEFT JOIN LOAN l
      ON l.Catalog_ID = m.Catalog_ID
    GROUP BY m.Catalog_ID
    ORDER BY Loan_Count DESC, m.Catalog_ID
""")
ranked_material_ids = [row[0] for row in cursor.fetchall()]

if not patrons or not ranked_material_ids:
    raise RuntimeError("Missing patrons or materials.")

reservation_weights = [
    1.0 / (rank ** RESERVATION_ZIPF_EXPONENT)
    for rank in range(1, len(ranked_material_ids) + 1)
]
reservation_cumulative_weights = []
total_reservation_weight = 0.0
for weight in reservation_weights:
    total_reservation_weight += weight
    reservation_cumulative_weights.append(total_reservation_weight)


def validate_reservation_data():
    failures = []

    cursor.execute("SELECT COUNT(*) FROM RESERVES")
    total_reservations = cursor.fetchone()[0]
    if total_reservations != NUM_RESERVATIONS:
        failures.append(
            f"row count is {total_reservations:,}, "
            f"expected {NUM_RESERVATIONS:,}"
        )

    cursor.execute("""
        SELECT
            SUM(p.Card_Number IS NULL
                OR r.Reserve_Date < p.Join_Date),
            SUM(m.Catalog_ID IS NULL),
            SUM(r.Reserve_Date > %s),
            SUM(r.Reserve_Status NOT IN (
                'Pending', 'Fulfilled', 'Cancelled'
            ))
        FROM RESERVES r
        LEFT JOIN PATRON p
          ON p.Card_Number = r.Card_Number
        LEFT JOIN MATERIAL m
          ON m.Catalog_ID = r.Catalog_ID
    """, (RESERVATION_END_DATE,))
    (
        invalid_membership_dates,
        invalid_materials,
        future_dates,
        invalid_statuses
    ) = cursor.fetchone()

    checks = (
        ("patron membership dates", invalid_membership_dates),
        ("material references", invalid_materials),
        ("reservation dates after November 18, 2026", future_dates),
        ("reservation statuses", invalid_statuses)
    )
    failures.extend(
        f"{label}: {count:,} violations"
        for label, count in checks
        if count
    )

    cursor.execute("""
        SELECT Catalog_ID, COUNT(*)
        FROM RESERVES
        GROUP BY Catalog_ID
    """)
    reservation_counts = dict(cursor.fetchall())
    top_material_count = max(
        1,
        ceil(len(ranked_material_ids) * 0.01)
    )
    top_reservations = sum(
        reservation_counts.get(catalog_id, 0)
        for catalog_id in ranked_material_ids[:top_material_count]
    )
    top_share = (
        top_reservations / total_reservations
        if total_reservations
        else 0.0
    )
    if top_share < 0.10:
        failures.append(
            f"top 1% of loan-popular titles account for "
            f"{top_share * 100:.2f}% of reservations, expected at least 10%"
        )

    return failures, {
        "total_reservations": total_reservations,
        "top_share": top_share
    }


reservation_failures, reservation_metrics = validate_reservation_data()

if not reservation_failures:
    print(
        f"RESERVES: existing dataset passed validation "
        f"({NUM_RESERVATIONS:,} reservations, "
        f"top 1% share {reservation_metrics['top_share'] * 100:.2f}%). "
        "Skipping rebuild."
    )
else:
    if reservation_metrics["total_reservations"]:
        raise RuntimeError(
            "Existing reservation records failed seed validation and were preserved. "
            "Only run the generator to initialize a fresh database."
        )
    print("RESERVES: initial load required:")
    for failure in reservation_failures:
        print(f"  - {failure}")

    insert_sql = """
    INSERT INTO RESERVES
    (Reservation_ID, Card_Number, Catalog_ID, Reserve_Date, Reserve_Status)
    VALUES (%s, %s, %s, %s, %s)
    """
    statuses = ["Pending", "Fulfilled", "Cancelled"]
    status_weights = [15, 75, 10]
    batch = []
    reservation_id = 1
    committed = False

    try:
        conn.commit()
        conn.start_transaction()

        for _ in range(NUM_RESERVATIONS):
            patron_id, join_date = reserve_rng.choice(patrons)
            popularity_pick = (
                reserve_rng.random() * total_reservation_weight
            )
            material_index = bisect_right(
                reservation_cumulative_weights,
                popularity_pick
            )
            catalog_id = ranked_material_ids[material_index]

            available_days = (RESERVATION_END_DATE - join_date).days
            reserve_date = join_date + timedelta(
                days=reserve_rng.randint(0, available_days)
            )
            status = reserve_rng.choices(
                statuses,
                weights=status_weights,
                k=1
            )[0]

            batch.append((
                reservation_id,
                patron_id,
                catalog_id,
                reserve_date,
                status
            ))
            reservation_id += 1

            if len(batch) >= BATCH_SIZE:
                cursor.executemany(insert_sql, batch)
                batch.clear()

        if batch:
            cursor.executemany(insert_sql, batch)

        rebuilt_failures, reservation_metrics = validate_reservation_data()
        if rebuilt_failures:
            raise RuntimeError(
                "Generated RESERVES data failed validation: "
                + "; ".join(rebuilt_failures)
            )

        conn.commit()
        committed = True
    except Exception:
        if not committed:
            conn.rollback()
        raise

    print(f"RESERVES: rebuilt {NUM_RESERVATIONS:,} rows")
    print(
        f"Top 1% of loan-popular titles account for "
        f"{reservation_metrics['top_share'] * 100:.2f}% of reservations"
    )


# Step 15: Generate 100,000 digital accesses

from datetime import datetime, time, timedelta

NUM_ACCESSES = 100000
BATCH_SIZE = 1000
access_rng = random.Random(SEED + 15)

# Retrieve patrons and membership dates
cursor.execute("""
    SELECT Card_Number, Join_Date
    FROM PATRON
    ORDER BY Card_Number
""")
patrons = cursor.fetchall()

# Resolve the access type from the concrete subtype for each digital title.
cursor.execute("""
    SELECT d.Catalog_ID, e.Catalog_ID IS NOT NULL, s.Catalog_ID IS NOT NULL
    FROM DIGITAL_MATERIAL d
    LEFT JOIN E_BOOK e USING (Catalog_ID)
    LEFT JOIN STREAMING s USING (Catalog_ID)
    ORDER BY d.Catalog_ID
""")
digital_titles = []
for catalog_id, is_ebook, is_streaming in cursor.fetchall():
    if is_ebook == is_streaming:
        raise RuntimeError(f"Digital material {catalog_id} needs exactly one concrete subtype.")
    digital_titles.append((catalog_id, "Download" if is_ebook else "Stream"))

if not patrons or not digital_titles:
    raise RuntimeError("Missing patrons or digital materials.")


def validate_digital_accesses():
    cursor.execute("""
        SELECT COUNT(*),
               COALESCE(SUM(a.Access_Type = 'Download'), 0),
               COALESCE(SUM(a.Access_Type = 'Stream'), 0),
               COALESCE(SUM(
                   (a.Access_Type = 'Download' AND e.Catalog_ID IS NULL)
                   OR (a.Access_Type = 'Stream' AND s.Catalog_ID IS NULL)
               ), 0)
        FROM ACCESSES a
        LEFT JOIN E_BOOK e USING (Catalog_ID)
        LEFT JOIN STREAMING s USING (Catalog_ID)
    """)
    total, downloads, streams, mismatches = cursor.fetchone()
    if total != NUM_ACCESSES or mismatches:
        raise RuntimeError(
            f"ACCESSES validation failed: {total:,} rows (expected {NUM_ACCESSES:,}), "
            f"{mismatches:,} access types do not match the material subtype."
        )
    return downloads, streams, mismatches


cursor.execute("SELECT COUNT(*) FROM ACCESSES")
existing_accesses = cursor.fetchone()[0]

if existing_accesses == 0:
    sql = """
    INSERT INTO ACCESSES
    (Card_Number, Catalog_ID, Access_Start, Access_End, Access_Type)
    VALUES (%s, %s, %s, %s, %s)
    """
    batch = []

    conn.commit()
    conn.start_transaction()
    try:
        for _ in range(NUM_ACCESSES):
            patron_id, join_date = access_rng.choice(patrons)
            catalog_id, access_type = access_rng.choice(digital_titles)

            available_days = (LOAN_REFERENCE_DATE - join_date).days
            access_date = join_date + timedelta(days=access_rng.randint(0, available_days))
            access_start = datetime.combine(
                access_date, time(access_rng.randint(8, 21), access_rng.randint(0, 59))
            )
            access_end = access_start + timedelta(minutes=access_rng.randint(5, 180))
            batch.append((patron_id, catalog_id, access_start, access_end, access_type))

            if len(batch) == BATCH_SIZE:
                cursor.executemany(sql, batch)
                batch.clear()

        if batch:
            cursor.executemany(sql, batch)

        download_count, stream_count, access_mismatches = validate_digital_accesses()
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
else:
    download_count, stream_count, access_mismatches = validate_digital_accesses()
    print("ACCESSES: existing dataset passed validation. Skipping insertion.")

print(f"ACCESSES: {download_count:,} downloads, {stream_count:,} streams")
print(f"Digital access type/subtype mismatches: {access_mismatches:,}")

# Final report: read exact row counts for every schema table.
table_names = [
    "ZIP_INFO",
    "MEMBERSHIP_RULES",
    "STAFF",
    "CREATOR",
    "SECTION_FLOOR",
    "SHELF",
    "PATRON",
    "PATRON_PHONE",
    "PUBLISHER",
    "MATERIAL",
    "PHYSICAL_MATERIAL",
    "DIGITAL_MATERIAL",
    "BOOK",
    "CD",
    "DVD",
    "E_BOOK",
    "STREAMING",
    "COPY",
    "LOAN",
    "CREATED_BY",
    "RESERVES",
    "ACCESSES"
]

print("\nFinal table row counts:")
for table_name in table_names:
    cursor.execute(f"SELECT COUNT(*) FROM `{table_name}`")
    row_count = cursor.fetchone()[0]
    print(f"{table_name}: {row_count:,}")


# Close database connection
cursor.close()
conn.close()

print("Data generation completed successfully!")
