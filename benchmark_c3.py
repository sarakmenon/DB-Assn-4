"""Repeat C2 and C3 on one disposable database, with matching Climate searches.
Requires original benchmark_c2.py, current db.py, and a populated source DB.
Preserves original C3-stage SQL/schema (pre-D3 and pre-C5) so the comparison
isolates the C3 changes. Never changes source tables. All writes are rolled back.
The original schema and report SQL below come from the submitted starter ZIP.
"""
import argparse
import csv
import json
import os
import re
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

import db
import benchmark_c2 as bench
import mysql.connector

KEYWORD = "Climate"
FT = "MATCH(m.Title) AGAINST (%(title)s IN NATURAL LANGUAGE MODE)"
LIKE = "m.Title LIKE %(title)s ESCAPE '!'"
INDEX_DDL = [
    "CREATE INDEX idx_loan_checkout_catalog ON LOAN (Checkout_Date, Catalog_ID)",
    "CREATE INDEX idx_loan_return_due ON LOAN (Return_Date, Due_Date)",
    "CREATE INDEX idx_loan_card_return ON LOAN (Card_Number, Return_Date)",
    "CREATE INDEX idx_material_genre_lang_year ON MATERIAL (Genre, Language, Pub_Year)",
    "CREATE INDEX idx_loan_catalog_card ON LOAN (Catalog_ID, Card_Number)",
    "CREATE FULLTEXT INDEX idx_material_title_fulltext ON MATERIAL (Title)",
]
REFERENCE_SCHEMA = r"""


CREATE TABLE ZIP_INFO (
    Zip VARCHAR(10) PRIMARY KEY,
    City VARCHAR(100) NOT NULL,
    State CHAR(2) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE MEMBERSHIP_RULES (
    Membership_Type VARCHAR(20) PRIMARY KEY,
    Max_Loans INT NOT NULL,
    Loan_Period_Days INT NOT NULL,
    Daily_Fine_Rate DECIMAL(6,2) NOT NULL,

    CONSTRAINT chk_max_loans
        CHECK (Max_Loans > 0),

    CONSTRAINT chk_loan_period
        CHECK (Loan_Period_Days > 0),

    CONSTRAINT chk_fine_rate
        CHECK (Daily_Fine_Rate >= 0)
) ENGINE=InnoDB;

CREATE TABLE STAFF (
    Employee_ID INT PRIMARY KEY AUTO_INCREMENT,
    F_Name VARCHAR(100) NOT NULL,
    L_Name VARCHAR(100) NOT NULL,
    Email VARCHAR(255) NOT NULL UNIQUE,
    Phone VARCHAR(20),
    Job_Title VARCHAR(100) NOT NULL,
    Hire_Date DATE NOT NULL,
    Password_Hash VARCHAR(255) DEFAULT NULL
) ENGINE=InnoDB;

CREATE TABLE CREATOR (
    Creator_ID INT PRIMARY KEY AUTO_INCREMENT,
    Name VARCHAR(200) NOT NULL,
    Biography TEXT
) ENGINE=InnoDB;

CREATE TABLE SECTION_FLOOR (
    Section VARCHAR(100) PRIMARY KEY,
    Floor INT NOT NULL
) ENGINE=InnoDB;

CREATE TABLE SHELF (
    Shelf_ID INT PRIMARY KEY AUTO_INCREMENT,
    Location_Desc VARCHAR(255) NOT NULL,
    Section VARCHAR(100) NOT NULL,

    -- RESTRICT preserves a section while shelves still reference it.
    CONSTRAINT fk_shelf_section
        FOREIGN KEY (Section)
        REFERENCES SECTION_FLOOR(Section)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE PATRON (
    Card_Number INT PRIMARY KEY AUTO_INCREMENT,
    F_Name VARCHAR(100) NOT NULL,
    L_Name VARCHAR(100) NOT NULL,
    Email VARCHAR(255) NOT NULL UNIQUE,
    Street VARCHAR(255) NOT NULL,
    Zip VARCHAR(10) NOT NULL,
    Membership_Type VARCHAR(20) NOT NULL,
    Join_Date DATE NOT NULL,
    Password_Hash VARCHAR(255) DEFAULT NULL,

    -- RESTRICT prevents deletion of ZIP information still used by patrons.
    CONSTRAINT fk_patron_zip
        FOREIGN KEY (Zip)
        REFERENCES ZIP_INFO(Zip)
        ON DELETE RESTRICT,

    -- RESTRICT prevents deletion of a membership rule while patrons use it.
    CONSTRAINT fk_patron_membership
        FOREIGN KEY (Membership_Type)
        REFERENCES MEMBERSHIP_RULES(Membership_Type)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE PATRON_PHONE (
    Card_Number INT NOT NULL,
    Phone VARCHAR(20) NOT NULL,

    PRIMARY KEY (Card_Number, Phone),

    -- CASCADE removes phone records when their patron is deleted.
    CONSTRAINT fk_phone_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE PUBLISHER (
    Publisher_ID INT PRIMARY KEY AUTO_INCREMENT,
    Name VARCHAR(200) NOT NULL,
    Street VARCHAR(255) NOT NULL,
    Zip VARCHAR(10) NOT NULL,
    Phone VARCHAR(20),
    Website VARCHAR(255),

    -- RESTRICT prevents deletion of ZIP information still used by publishers.
    CONSTRAINT fk_publisher_zip
        FOREIGN KEY (Zip)
        REFERENCES ZIP_INFO(Zip)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE MATERIAL (
    Catalog_ID INT PRIMARY KEY AUTO_INCREMENT,
    Title VARCHAR(255) NOT NULL,
    Pub_Year SMALLINT NOT NULL,
    Genre VARCHAR(100) NOT NULL,
    Language VARCHAR(100) NOT NULL,
    Publisher_ID INT NOT NULL,

    -- Every cataloged material is required to have a valid publication year.
    CONSTRAINT chk_pub_year
        CHECK (Pub_Year BETWEEN 1000 AND 2100),

    -- RESTRICT preserves publisher records while they supply catalog materials.
    CONSTRAINT fk_material_publisher
        FOREIGN KEY (Publisher_ID)
        REFERENCES PUBLISHER(Publisher_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE PHYSICAL_MATERIAL (
    Catalog_ID INT PRIMARY KEY,

    -- CASCADE removes the physical subtype record when its material is deleted.
    CONSTRAINT fk_physical_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE DIGITAL_MATERIAL (
    Catalog_ID INT PRIMARY KEY,

    -- CASCADE removes the digital subtype record when its material is deleted.
    CONSTRAINT fk_digital_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE BOOK (
    Catalog_ID INT PRIMARY KEY,
    ISBN VARCHAR(20) NOT NULL UNIQUE,
    Page_Count INT NOT NULL,
    Format VARCHAR(20) NOT NULL,

    CONSTRAINT chk_book_pages
        CHECK (Page_Count > 0),

    CONSTRAINT chk_book_format
        CHECK (Format IN ('Hardcover', 'Paperback')),

    -- CASCADE removes the book record when its physical subtype record is deleted.
    CONSTRAINT fk_book_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE CD (
    Catalog_ID INT PRIMARY KEY,
    Track_Count INT NOT NULL,
    Duration_Min INT NOT NULL,

    CONSTRAINT chk_cd_tracks
        CHECK (Track_Count > 0),

    CONSTRAINT chk_cd_duration
        CHECK (Duration_Min > 0),

    -- CASCADE removes the CD record when its physical subtype record is deleted.
    CONSTRAINT fk_cd_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE DVD (
    Catalog_ID INT PRIMARY KEY,
    Runtime_Min INT NOT NULL,
    MPAA_Rating VARCHAR(10),
    Region_Code VARCHAR(10),

    CONSTRAINT chk_dvd_runtime
        CHECK (Runtime_Min > 0),

    -- CASCADE removes the DVD record when its physical subtype record is deleted.
    CONSTRAINT fk_dvd_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE E_BOOK (
    Catalog_ID INT PRIMARY KEY,
    File_Format VARCHAR(20) NOT NULL,
    File_Size_MB DECIMAL(10,2) NOT NULL,
    Num_Licenses INT NOT NULL,

    CONSTRAINT chk_ebook_size
        CHECK (File_Size_MB > 0),

    CONSTRAINT chk_ebook_licenses
        CHECK (Num_Licenses >= 0),

    -- CASCADE removes the e-book record when its digital subtype record is deleted.
    CONSTRAINT fk_ebook_digital
        FOREIGN KEY (Catalog_ID)
        REFERENCES DIGITAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE STREAMING (
    Catalog_ID INT PRIMARY KEY,
    Access_URL VARCHAR(500) NOT NULL,
    License_Expiry DATE NOT NULL,
    Max_Streams INT NOT NULL,

    CONSTRAINT chk_max_streams
        CHECK (Max_Streams >= 0),

    -- CASCADE removes the streaming record when its digital subtype record is deleted.
    CONSTRAINT fk_streaming_digital
        FOREIGN KEY (Catalog_ID)
        REFERENCES DIGITAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE COPY (
    Catalog_ID INT NOT NULL,
    Copy_Number INT NOT NULL,
    Status VARCHAR(20) NOT NULL DEFAULT 'Available',
    Acquisition_Date DATE NOT NULL,
    `Condition` VARCHAR(50) NOT NULL,
    Shelf_ID INT NOT NULL,

    PRIMARY KEY (Catalog_ID, Copy_Number),

    CONSTRAINT chk_copy_status
        CHECK (Status IN (
            'Available',
            'Checked Out',
            'Lost',
            'Damaged'
        )),

    CONSTRAINT chk_copy_number
        CHECK (Copy_Number > 0),

    -- RESTRICT preserves a physical title while inventory copies reference it.
    CONSTRAINT fk_copy_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE RESTRICT,

    -- RESTRICT preserves a shelf while physical copies use it as their home location.
    CONSTRAINT fk_copy_shelf
        FOREIGN KEY (Shelf_ID)
        REFERENCES SHELF(Shelf_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE LOAN (
    Loan_ID BIGINT PRIMARY KEY AUTO_INCREMENT,
    Checkout_Date DATE NOT NULL,
    Due_Date DATE NOT NULL,
    Return_Date DATE,
    Fine_Amount DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    Employee_ID INT NOT NULL,
    Card_Number INT NOT NULL,
    Catalog_ID INT NOT NULL,
    Copy_Number INT NOT NULL,

    CONSTRAINT chk_loan_due_date
        CHECK (Due_Date > Checkout_Date),

    CONSTRAINT chk_loan_return_date
        CHECK (
            Return_Date IS NULL
            OR Return_Date >= Checkout_Date
        ),

    CONSTRAINT chk_loan_fine
        CHECK (Fine_Amount >= 0),

    -- RESTRICT preserves historical loans and the staff member who processed them.
    CONSTRAINT fk_loan_staff
        FOREIGN KEY (Employee_ID)
        REFERENCES STAFF(Employee_ID)
        ON DELETE RESTRICT,

    -- RESTRICT preserves patron loan history.
    CONSTRAINT fk_loan_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE RESTRICT,

    -- RESTRICT preserves circulation history and prevents deleting a loaned copy.
    CONSTRAINT fk_loan_copy
        FOREIGN KEY (Catalog_ID, Copy_Number)
        REFERENCES COPY(Catalog_ID, Copy_Number)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE CREATED_BY (
    Catalog_ID INT NOT NULL,
    Creator_ID INT NOT NULL,
    Role VARCHAR(100) NOT NULL,

    PRIMARY KEY (Catalog_ID, Creator_ID),

    -- CASCADE removes creator associations when their material is deleted.
    CONSTRAINT fk_created_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE CASCADE,

    -- RESTRICT preserves creators while catalog associations still reference them.
    CONSTRAINT fk_created_creator
        FOREIGN KEY (Creator_ID)
        REFERENCES CREATOR(Creator_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE RESERVES (
    Reservation_ID BIGINT PRIMARY KEY AUTO_INCREMENT,
    Card_Number INT NOT NULL,
    Catalog_ID INT NOT NULL,
    Reserve_Date DATE NOT NULL,
    Reserve_Status VARCHAR(20) NOT NULL DEFAULT 'Pending',

    CONSTRAINT chk_reserve_status
        CHECK (Reserve_Status IN (
            'Pending',
            'Fulfilled',
            'Cancelled'
        )),

    -- RESTRICT preserves patron reservation history.
    CONSTRAINT fk_reserves_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE RESTRICT,

    -- RESTRICT preserves catalog records referenced by historical reservations.
    CONSTRAINT fk_reserves_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE ACCESSES (
    Access_ID BIGINT PRIMARY KEY AUTO_INCREMENT,
    Card_Number INT NOT NULL,
    Catalog_ID INT NOT NULL,
    Access_Start DATETIME NOT NULL,
    Access_End DATETIME,
    Access_Type VARCHAR(20) NOT NULL,

    CONSTRAINT chk_access_type
        CHECK (Access_Type IN ('Download', 'Stream')),

    CONSTRAINT chk_access_dates
        CHECK (
            Access_End IS NULL
            OR Access_End >= Access_Start
        ),

    -- RESTRICT preserves patron digital-access history.
    CONSTRAINT fk_access_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE RESTRICT,

    -- RESTRICT prevents deletion of digital titles with recorded access history.
    CONSTRAINT fk_access_digital
        FOREIGN KEY (Catalog_ID)
        REFERENCES DIGITAL_MATERIAL(Catalog_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

DELIMITER //

CREATE TRIGGER trg_physical_only
BEFORE INSERT ON PHYSICAL_MATERIAL
FOR EACH ROW
BEGIN
    DECLARE parent_id INT;

    SELECT Catalog_ID INTO parent_id
    FROM MATERIAL
    WHERE Catalog_ID = NEW.Catalog_ID
    FOR UPDATE;

    IF EXISTS (
        SELECT 1
        FROM DIGITAL_MATERIAL
        WHERE Catalog_ID = NEW.Catalog_ID
    ) THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Material is already digital';
    END IF;
END//

DELIMITER ;

DELIMITER //

CREATE TRIGGER trg_digital_only
BEFORE INSERT ON DIGITAL_MATERIAL
FOR EACH ROW
BEGIN
    DECLARE parent_id INT;

    SELECT Catalog_ID INTO parent_id
    FROM MATERIAL
    WHERE Catalog_ID = NEW.Catalog_ID
    FOR UPDATE;

    IF EXISTS (
        SELECT 1
        FROM PHYSICAL_MATERIAL
        WHERE Catalog_ID = NEW.Catalog_ID
    ) THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Material is already physical';
    END IF;
END//

DELIMITER ;

DELIMITER //

CREATE TRIGGER trg_physical_only_update
BEFORE UPDATE ON PHYSICAL_MATERIAL
FOR EACH ROW
BEGIN
    IF NEW.Catalog_ID <> OLD.Catalog_ID THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT =
            'Cannot change physical material Catalog_ID';
    END IF;
END//

DELIMITER ;

DELIMITER //

CREATE TRIGGER trg_digital_only_update
BEFORE UPDATE ON DIGITAL_MATERIAL
FOR EACH ROW
BEGIN
    IF NEW.Catalog_ID <> OLD.Catalog_ID THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT =
            'Cannot change digital material Catalog_ID';
    END IF;
END//

DELIMITER ;

"""
ORIGINAL_OVERDUE_ROWS_SQL = '\nSELECT l.Loan_ID, l.Catalog_ID, l.Copy_Number, l.Checkout_Date, l.Due_Date,\n       m.Title, p.Card_Number, p.F_Name, p.L_Name, p.Email, p.Street, p.Zip,\n       z.City, z.State, p.Membership_Type,\n       DATEDIFF(%(today)s, l.Due_Date) AS overdue_days,\n       DATEDIFF(%(today)s, l.Due_Date) * r.Daily_Fine_Rate AS accrued_fine\nFROM LOAN l\nJOIN MATERIAL m ON m.Catalog_ID = l.Catalog_ID\nJOIN PATRON p ON p.Card_Number = l.Card_Number\nJOIN ZIP_INFO z ON z.Zip = p.Zip\nJOIN MEMBERSHIP_RULES r ON r.Membership_Type = p.Membership_Type\nWHERE l.Return_Date IS NULL AND l.Due_Date < %(today)s\nORDER BY l.Due_Date ASC, l.Loan_ID ASC\nLIMIT %(limit)s OFFSET %(offset)s\n'
ORIGINAL_GENRE_MEMBERSHIP_SQL = '\nSELECT r.Membership_Type, COALESCE(t.loan_count, 0) AS loan_count,\n       SUM(COALESCE(t.loan_count, 0)) OVER () AS total\nFROM MEMBERSHIP_RULES r\nLEFT JOIN (\n    SELECT p.Membership_Type, COUNT(*) AS loan_count\n    FROM MATERIAL m\n    JOIN LOAN l ON l.Catalog_ID = m.Catalog_ID\n    JOIN PATRON p ON p.Card_Number = l.Card_Number\n    WHERE m.Genre = %s\n    GROUP BY p.Membership_Type\n) AS t ON t.Membership_Type = r.Membership_Type\nORDER BY loan_count DESC, r.Membership_Type ASC\n'



def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, default=str) + '\n', encoding='utf-8')


def clone_data(conn, source_name):
    tables = re.findall(r'(?m)^CREATE TABLE (\w+)', REFERENCE_SCHEMA)
    with conn.cursor() as cur:
        cur.execute(REFERENCE_SCHEMA)
        for _, result in cur.fetchsets():
            list(result)
        for table in tables:
            cur.execute(f'SELECT * FROM `{table}` LIMIT 0')
            cols = ', '.join(f'`{c}`' for c in cur.column_names)
            cur.fetchall()
            cur.execute(f'INSERT INTO `{table}` ({cols}) SELECT {cols} FROM `{source_name}`.`{table}`')
    conn.commit()


def measure(conn, statement):
    sql, params = statement['sql'], statement['parameters']
    write = sql.split()[0].upper() in {'INSERT', 'UPDATE', 'DELETE'}
    locking = bool(re.search(r'FOR (UPDATE|SHARE)\s*$', sql, re.I))
    isolation = 'READ COMMITTED' if write or locking else 'REPEATABLE READ'
    readonly = not (write or locking)
    def start():
        conn.start_transaction(isolation_level=isolation, readonly=readonly)
    start()
    try:
        with conn.cursor(dictionary=True) as cur:
            cur.execute('EXPLAIN FORMAT=TRADITIONAL ' + sql, params)
            classic = cur.fetchall()
    finally:
        conn.rollback()
    client_times, root_times, trees, root_rows, root_estimates, results = [], [], [], [], [], []
    analyze_error = None
    # Separate normal execution from EXPLAIN ANALYZE. Client timings include
    # optimization, execute, fetch and transport, but not begin/rollback.
    for run in range(6):
        start()
        try:
            with conn.cursor() as cur:
                t = perf_counter_ns()
                cur.execute(sql, params)
                values = cur.fetchall() if cur.with_rows else None
                affected = len(values) if values is not None else cur.rowcount
                elapsed = (perf_counter_ns() - t) / 1_000_000
                if run:
                    client_times.append(elapsed)
                    results.append(affected)
        finally:
            conn.rollback()
        if not write and analyze_error is None:
            start()
            try:
                with conn.cursor() as cur:
                    try:
                        cur.execute('EXPLAIN ANALYZE ' + sql, params)
                        tree = '\n'.join(str(row[0]) for row in cur.fetchall())
                    except mysql.connector.Error as exc:
                        if exc.errno not in (1064, 1235, 1295):
                            raise
                        analyze_error = str(exc)
                    else:
                        if run:
                            trees.append(tree)
                            first = tree.splitlines()[0]
                            actual = bench.ACTUAL.search(first)
                            estimate = bench.ESTIMATE.search(first)
                            if actual:
                                root_times.append(float(actual[1]))
                                root_rows.append(float(actual[2]))
                            if estimate:
                                root_estimates.append(float(estimate[1]))
            finally:
                conn.rollback()
    if len(set(results)) != 1:
        raise RuntimeError(f'Inconsistent affected/output rows: {statement["id"]}: {results}')
    return ({'id': statement['id'], 'operation': statement['operation'], 'statement': statement['label'],
             'access_key_table_estimates': bench.table_access(classic),
             'root_estimated_rows': root_estimates[0] if root_estimates else None,
             'root_actual_rows': root_rows[0] if root_rows else None,
             'actual_output_or_affected_rows': results[0],
             'median_client_ms': median(client_times),
             'median_root_ms': median(root_times) if len(root_times) == 5 else None,
             **{f'client_run_{i}_ms': x for i,x in enumerate(client_times,1)},
             **{f'root_run_{i}_ms': root_times[i-1] if len(root_times) == 5 else None for i in range(1,6)}},
            {**statement, 'plan': classic},
            {**statement, 'runs': trees, 'unsupported': analyze_error,
             'reason': 'DML measured separately' if write else None})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, default=Path('c3_fulltext_results'))
    p.add_argument('--allow-other-version', action='store_true', help='Preliminary only unless instructor approves the version')
    args = p.parse_args()
    original_search = db.search_queries
    original_catalog = db.load_catalog
    previous_reports = db.OVERDUE_ROWS_SQL, db.GENRE_MEMBERSHIP_SQL
    # Verify the actual app predicate was changed, rather than silently benchmarking
    # a different implementation from the live app.
    f, y = db.parse_filters({'title': KEYWORD})
    count, page, params = original_search(f,y,None)
    if FT not in count or FT not in page or params['title'] != KEYWORD:
        raise RuntimeError('First make the two db.py changes exactly as instructed.')
    old_setting = os.environ.get('DB_NAME')
    clone_name = 'pinecrest_ft_' + uuid4().hex
    with db.connect() as source:
        source_name = bench.one(source, 'SELECT DATABASE()')[0]
        version, comment = bench.one(source, 'SELECT VERSION(), @@version_comment')
        print(f'Server: {version} ({comment})', flush=True)
        m = re.match(r'^(\d+)\.(\d+)\.(\d+)', version)
        if not m or not (int(m[1]) == 8 and tuple(map(int,m.groups())) >= (8,0,18)) or 'mariadb' in (version+' '+comment).lower():
            if not args.allow_other_version:
                raise RuntimeError('Assignment specifies MySQL 8.0.18+; verify instructor approval before using another version.')
            print('WARNING: non-MySQL-8 run; do not claim MySQL 8 evidence.', flush=True)
        if not re.fullmatch(r'\w+', source_name):
            raise ValueError('Unexpected source database name')
        if args.output.exists():
            raise FileExistsError(f'Use a new output directory: {args.output}')
        args.output.mkdir(parents=True)
        charset, collation = bench.one(source, """SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME
            FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=DATABASE()""")
        if not all(re.fullmatch(r'\w+', v) for v in (charset,collation)):
            raise ValueError('Unexpected charset or collation')
        source.rollback()
        with source.cursor() as cur:
            cur.execute(f'CREATE DATABASE `{clone_name}` CHARACTER SET {charset} COLLATE {collation}')
        try:
            os.environ['DB_NAME'] = clone_name
            with db.connect() as conn:
                print(f'Copying source into {clone_name}', flush=True)
                clone_data(conn, source_name)
                data = bench.collect_dataset(conn)
                # Check the clone still contains the expected project scale.
                counts = {k.lower(): v for k,v in data['counts'].items()}
                for name,minimum in {'material':50000,'copy':100000,'loan':500000,'patron':20000,'creator':15000,'publisher':500,'reserves':50000,'accesses':100000}.items():
                    if counts.get(name,0) < minimum:
                        raise RuntimeError(f'Insufficient rows in {name}')
                conn.rollback()
                db.OVERDUE_ROWS_SQL = ORIGINAL_OVERDUE_ROWS_SQL
                db.GENRE_MEMBERSHIP_SQL = ORIGINAL_GENRE_MEMBERSHIP_SQL
                # Only alter the catalog keyword argument in the historical workload;
                # preserve the exact ISBN and all other operations/parameters.
                def catalog(conn_arg, args_arg):
                    if args_arg.get('title') == 'the':
                        args_arg = {**args_arg, 'title': KEYWORD}
                    return original_catalog(conn_arg, args_arg)
                db.load_catalog = catalog
                def baseline_search(filters, years, as_of):
                    count_sql, page_sql, values = original_search(filters, years, as_of)
                    if filters['title']:
                        count_sql = count_sql.replace(FT, LIKE)
                        page_sql = page_sql.replace(FT, LIKE)
                        values['title'] = db.like_pattern(filters['title'])
                    return count_sql, page_sql, values
                phase_results = {}
                # Freeze the selected workload fixture values across both phases.
                operations = bench.workload(conn, data['date'])
                operations[1][1]['keyword'] = KEYWORD
                operations.append(('Title-only catalog', {'keyword':KEYWORD,'page':1,'sort':'title ASC'},
                                   lambda c: original_catalog(c, {'title':KEYWORD})))
                labels = list(bench.LABELS) + [bench.LABELS[1]]
                for phase in ('baseline', 'indexed_fulltext'):
                    folder = args.output / phase
                    folder.mkdir()
                    db.search_queries = baseline_search if phase == 'baseline' else original_search
                    if phase == 'indexed_fulltext':
                        with conn.cursor() as cur:
                            for ddl in INDEX_DDL:
                                print(ddl, flush=True)
                                cur.execute(ddl)
                        conn.commit()
                    env = {**data, 'version_comment':comment, 'phase':phase,
                           'index_signature':bench.index_signature(conn),
                           'operations':[{'name':n,'parameters':a} for n,a,_ in operations],
                           'schema_note':'C3-stage original schema and report SQL; no later D3 or C5 changes'}
                    conn.rollback()
                    dump(folder/'environment.json',env)
                    times, classic, trees, search_outputs = [],[],[],{}
                    for i,(name,parameters,run) in enumerate(operations,1):
                        trace = bench.TraceConnection(conn)
                        try:
                            result = run(trace)
                        finally:
                            conn.rollback()
                        if len(trace.trace) != len(labels[i-1]):
                            raise RuntimeError(f'{name}: expected {len(labels[i-1])} statements, got {len(trace.trace)}; check search returns a nonempty page.')
                        if i in (2,9):
                            context,status = result
                            if status != 200 or not context['rows']:
                                raise RuntimeError(f'{name}: no matching titles or failed request')
                            search_outputs[name] = {'total':context['total'], 'page_ids':[r['Catalog_ID'] for r in context['rows']]}
                            print(f'{phase} {name}: {context["total"]} matches', flush=True)
                        for j,((sql,params),label) in enumerate(zip(trace.trace, labels[i-1]),1):
                            t,c,e = measure(conn, {'id':f'{i}.{j}','operation':name,'label':label,'sql':sql,'parameters':params})
                            times.append(t); classic.append(c); trees.append(e)
                        print(f'{phase}: {name} ({len(trace.trace)} statements)', flush=True)
                        # Persist evidence after each operation.
                        with (folder/'timings.csv').open('w',newline='',encoding='utf-8') as out:
                            w=csv.DictWriter(out,fieldnames=list(times[0])); w.writeheader(); w.writerows(times)
                        dump(folder/'explain.json',classic); dump(folder/'explain_analyze.json',trees)
                        dump(folder/'search_outputs.json',search_outputs)
                    phase_results[phase]=(times,search_outputs)
                a, old_out=phase_results['baseline']; b,new_out=phase_results['indexed_fulltext']
                print('LIKE outputs:',old_out,flush=True); print('FULLTEXT outputs:',new_out,flush=True)
                comparison=[]
                for before,after in zip(a,b):
                    assert before['id']==after['id']
                    x,y=before['median_client_ms'],after['median_client_ms']
                    r,s=before['median_root_ms'],after['median_root_ms']
                    comparison.append({'id':before['id'],'statement':before['statement'],
                      'before_client_ms':x,'after_client_ms':y,'client_speedup':x/y if y else None,
                      'before_root_ms':r,'after_root_ms':s,'root_speedup':r/s if r is not None and s else None})
                with (args.output/'comparison.csv').open('w',newline='',encoding='utf-8') as out:
                    w=csv.DictWriter(out,fieldnames=list(comparison[0])); w.writeheader(); w.writerows(comparison)
        finally:
            db.search_queries = original_search
            db.load_catalog = original_catalog
            db.OVERDUE_ROWS_SQL,db.GENRE_MEMBERSHIP_SQL = previous_reports
            if old_setting is None: os.environ.pop('DB_NAME',None)
            else: os.environ['DB_NAME']=old_setting
            with source.cursor() as cur:
                cur.execute(f'DROP DATABASE `{clone_name}`')
            print(f'Removed disposable database {clone_name}',flush=True)
    print(f'Saved {args.output.resolve()}',flush=True)


if __name__ == '__main__':
    main()
