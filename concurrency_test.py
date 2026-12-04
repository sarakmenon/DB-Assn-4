"""D4: twenty concurrent requests, broken versus real application transactions.
Run from the project directory. All destructive operations target a disposable DB.
"""
import csv
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import db

ROOT = Path(__file__).resolve().parent
N = 20
REPEATS = 10


def query(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall() if cur.with_rows else []


def scalar(conn, sql, args=()):
    return query(conn, sql, args)[0][0]


def copy_database(conn, source):
    schema = (ROOT / 'schema.sql').read_text(encoding='utf-8-sig')
    tables = re.findall(r'(?im)^CREATE TABLE (\w+)', schema)

    schema = re.sub(
        r'(?im)^\s*(?:CREATE DATABASE|USE)\b[^;]*;\s*',
        '\n',
        schema
    )

    with conn.cursor() as cur:
        cur.execute(schema)

        for _, result in cur.fetchsets():
            list(result)

    for table in tables:
        cols = query(conn, '''
            SELECT COLUMN_NAME
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA=DATABASE()
              AND TABLE_NAME=%s
              AND EXTRA NOT LIKE '%%GENERATED%%'
            ORDER BY ORDINAL_POSITION
        ''', (table,))

        names = ', '.join('`' + c[0] + '`' for c in cols)

        query(conn,
              f'INSERT INTO `{table}` ({names}) '
              f'SELECT {names} FROM `{source}`.`{table}`')

    conn.commit()

    # Match all six C3 indexes.
    for table, name, cols in [
        ('LOAN', 'idx_loan_checkout_catalog',
         'Checkout_Date, Catalog_ID'),

        ('LOAN', 'idx_loan_return_due',
         'Return_Date, Due_Date'),

        ('LOAN', 'idx_loan_card_return',
         'Card_Number, Return_Date'),

        ('LOAN', 'idx_loan_catalog_card',
         'Catalog_ID, Card_Number'),

        ('MATERIAL', 'idx_material_genre_lang_year',
         'Genre, Language, Pub_Year'),
    ]:
        if not scalar(conn, '''
            SELECT COUNT(*)
            FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA=DATABASE()
              AND TABLE_NAME=%s
              AND INDEX_NAME=%s
        ''', (table, name)):

            query(conn, f'CREATE INDEX {name} ON {table} ({cols})')

    # Create the sixth C3 index.
    if not scalar(conn, """
        SELECT COUNT(*)
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA=DATABASE()
          AND TABLE_NAME='MATERIAL'
          AND INDEX_NAME='idx_material_title_fulltext'
    """):
        query(conn, '''
            CREATE FULLTEXT INDEX idx_material_title_fulltext
            ON MATERIAL (Title)
        ''')

    # Verify that the D3 constraint exists.
    if not scalar(conn, """
        SELECT COUNT(*)
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA=DATABASE()
          AND TABLE_NAME='LOAN'
          AND INDEX_NAME='uq_one_open_loan'
          AND NON_UNIQUE=0
    """):
        raise RuntimeError('D3 constraint missing from schema.sql')

    conn.commit()

    print('All six C3 indexes and D3 constraint verified.',
          flush=True)


def broken_checkout(conn, patron, staff, catalog, copy, checked):
    # Deliberately unsafe: autocommit statements, no locking reads.
    conn.autocommit = True

    with conn.cursor(dictionary=True) as cur:
        cur.execute(
            'SELECT Status FROM COPY '
            'WHERE Catalog_ID=%s AND Copy_Number=%s',
            (catalog, copy)
        )

        status = cur.fetchone()['Status']

        rules = db.membership_rules(
            cur, db.get_patron(cur, patron)
        )

        active = db.active_loan_count(cur, patron)
        existing = db.other_active_loan(cur, catalog, copy)
        today = db.database_today(cur)

        if (
            status != 'Available'
            or existing
            or active >= rules['Max_Loans']
        ):
            raise RuntimeError(
                'Broken checkout fixture was not eligible'
            )

        # Force all requests to finish their stale reads
        # before any writes.
        checked.wait(timeout=120)

        cur.execute('''
            INSERT INTO LOAN (
                Checkout_Date, Due_Date, Return_Date,
                Fine_Amount, Employee_ID, Card_Number,
                Catalog_ID, Copy_Number
            )
            VALUES (%s,%s,NULL,0,%s,%s,%s,%s)
        ''', (
            today,
            today + timedelta(days=rules['Loan_Period_Days']),
            staff,
            patron,
            catalog,
            copy
        ))

        db.set_copy_status(
            cur, catalog, copy, 'Checked Out'
        )


def broken_borrow(conn, patron, ebook, checked):
    # Deliberately unsafe: no transaction-level locking.
    conn.autocommit = True

    with conn.cursor(dictionary=True) as cur:
        cur.execute(
            'SELECT Num_Licenses FROM E_BOOK '
            'WHERE Catalog_ID=%s',
            (ebook,)
        )

        capacity = cur.fetchone()['Num_Licenses']

        rules = db.membership_rules(
            cur, db.get_patron(cur, patron)
        )

        now = db.database_now(cur)

        cur.execute('''
            SELECT COUNT(*) AS used
            FROM ACCESSES a
            WHERE a.Catalog_ID=%(catalog)s
              AND a.Access_Type='Download'
              AND
        ''' + db.ACTIVE_ACCESS_WINDOW, {
            'catalog': ebook,
            'as_of': now
        })

        if cur.fetchone()['used'] >= capacity:
            raise RuntimeError(
                'Broken borrow fixture was not eligible'
            )

        checked.wait(timeout=120)

        cur.execute('''
            INSERT INTO ACCESSES (
                Card_Number, Catalog_ID,
                Access_Start, Access_End, Access_Type
            )
            VALUES (%s,%s,%s,%s,'Download')
        ''', (
            patron,
            ebook,
            now,
            now + timedelta(days=rules['Loan_Period_Days'])
        ))


def main():
    results = []
    clone = 'pinecrest_d4_' + uuid4().hex

    with db.connect() as source:

        version, comment, port = query(
            source,
            'SELECT VERSION(), @@version_comment, @@port'
        )[0]

        print(
            f'Server: {version} ({comment}), port {port}',
            flush=True
        )

        original = scalar(source, 'SELECT DATABASE()')

        if not re.fullmatch(r'\w+', original):
            raise RuntimeError('Unexpected database name')

        old = os.environ.get('DB_NAME')

        query(source, f'CREATE DATABASE `{clone}`')

        try:
            os.environ['DB_NAME'] = clone

            with db.connect() as admin:

                print(
                    'Creating disposable database:',
                    clone,
                    flush=True
                )

                copy_database(admin, original)

                # Choose 20 distinct patrons with at least
                # one spare physical loan slot.
                patrons = [r[0] for r in query(admin, '''
                    SELECT p.Card_Number
                    FROM PATRON p
                    JOIN MEMBERSHIP_RULES m
                        ON m.Membership_Type=p.Membership_Type
                    LEFT JOIN LOAN l
                        ON l.Card_Number=p.Card_Number
                        AND l.Return_Date IS NULL
                    GROUP BY p.Card_Number, m.Max_Loans
                    HAVING COUNT(l.Loan_ID)<m.Max_Loans
                    ORDER BY p.Card_Number
                    LIMIT 20
                ''')]

                if len(patrons) != N:
                    raise RuntimeError('Not enough eligible patrons')

                catalog, copy = query(admin, '''
                    SELECT c.Catalog_ID, c.Copy_Number
                    FROM COPY c
                    WHERE c.Status='Available'
                      AND NOT EXISTS (
                          SELECT 1
                          FROM LOAN l
                          WHERE l.Catalog_ID=c.Catalog_ID
                            AND l.Copy_Number=c.Copy_Number
                            AND l.Return_Date IS NULL
                      )
                    ORDER BY c.Catalog_ID, c.Copy_Number
                    LIMIT 1
                ''')[0]

                staff = scalar(
                    admin,
                    'SELECT MIN(Employee_ID) FROM STAFF'
                )

                ebook = scalar(
                    admin,
                    'SELECT MIN(Catalog_ID) FROM E_BOOK'
                )

                # Establish a single free license.
                # Only the disposable database is changed.
                query(
                    admin,
                    'DELETE FROM ACCESSES WHERE Catalog_ID=%s',
                    (ebook,)
                )

                query(
                    admin,
                    'UPDATE E_BOOK SET Num_Licenses=1 '
                    'WHERE Catalog_ID=%s',
                    (ebook,)
                )

                admin.commit()

                print(
                    f'Fixture: copy={catalog}#{copy}, '
                    f'ebook={ebook}, licenses=1, patrons={patrons}',
                    flush=True
                )

                def reset(kind):

                    if kind == 'checkout':
                        query(admin, '''
                            DELETE FROM LOAN
                            WHERE Catalog_ID=%s
                              AND Copy_Number=%s
                              AND Return_Date IS NULL
                        ''', (catalog, copy))

                        query(admin, """
                            UPDATE COPY
                            SET Status='Available'
                            WHERE Catalog_ID=%s
                              AND Copy_Number=%s
                        """, (catalog, copy))

                    else:
                        query(
                            admin,
                            'DELETE FROM ACCESSES '
                            'WHERE Catalog_ID=%s',
                            (ebook,)
                        )

                    admin.commit()

                def run(mode, kind, trial):

                    reset(kind)

                    launch = Barrier(N)
                    checked = Barrier(N)

                    def worker(patron):
                        try:
                            with db.connect() as conn:

                                launch.wait(timeout=120)

                                if mode == 'broken':

                                    if kind == 'checkout':
                                        broken_checkout(
                                            conn,
                                            patron,
                                            staff,
                                            catalog,
                                            copy,
                                            checked
                                        )
                                    else:
                                        broken_borrow(
                                            conn,
                                            patron,
                                            ebook,
                                            checked
                                        )

                                elif kind == 'checkout':
                                    db.checkout_copy(
                                        conn,
                                        staff,
                                        patron,
                                        catalog,
                                        copy
                                    )

                                else:
                                    db.start_access(
                                        conn,
                                        patron,
                                        ebook,
                                        'Download'
                                    )

                            return 'success', ''

                        except db.CirculationError as exc:
                            return 'rejected', str(exc)

                        except Exception as exc:
                            launch.abort()
                            checked.abort()
                            return 'error', repr(exc)

                    with ThreadPoolExecutor(max_workers=N) as pool:
                        outcomes = list(pool.map(worker, patrons))

                    success = sum(
                        s == 'success' for s, _ in outcomes
                    )

                    rejected = sum(
                        s == 'rejected' for s, _ in outcomes
                    )

                    errors = [
                        msg for s, msg in outcomes
                        if s == 'error'
                    ]

                    if kind == 'checkout':
                        active = scalar(admin, '''
                            SELECT COUNT(*)
                            FROM LOAN
                            WHERE Catalog_ID=%s
                              AND Copy_Number=%s
                              AND Return_Date IS NULL
                        ''', (catalog, copy))

                        status = scalar(admin, '''
                            SELECT Status
                            FROM COPY
                            WHERE Catalog_ID=%s
                              AND Copy_Number=%s
                        ''', (catalog, copy))

                    else:
                        active = scalar(admin, """
                            SELECT COUNT(*)
                            FROM ACCESSES
                            WHERE Catalog_ID=%s
                              AND Access_Type='Download'
                              AND Access_Start<=CURRENT_TIMESTAMP
                              AND (
                                  Access_End IS NULL
                                  OR Access_End>CURRENT_TIMESTAMP
                              )
                        """, (ebook,))

                        status = 'n/a'

                    admin.commit()

                    expected_rejection = (
                        'Copy unavailable'
                        if kind == 'checkout'
                        else 'No e-book licenses'
                    )

                    valid_rejections = all(
                        expected_rejection in msg
                        for s, msg in outcomes
                        if s == 'rejected'
                    )

                    passed = (
                        not errors
                        and active == success
                        and (
                            kind != 'checkout'
                            or status == 'Checked Out'
                        )
                        and (
                            (success > 1)
                            if mode == 'broken'
                            else (
                                success == 1
                                and rejected == N - 1
                                and valid_rejections
                            )
                        )
                    )

                    print(
                        f'{mode:6} {kind:8} trial {trial:2}: '
                        f'success={success}, '
                        f'rejected={rejected}, '
                        f'errors={len(errors)}, '
                        f'active={active}, '
                        f'status={status}, '
                        f'{"PASS" if passed else "FAIL"}',
                        flush=True
                    )

                    if errors:
                        print(
                            'Unexpected errors:',
                            errors,
                            flush=True
                        )

                    results.append((
                        mode,
                        kind,
                        trial,
                        N,
                        success,
                        rejected,
                        len(errors),
                        active,
                        status,
                        passed,
                        '; '.join(sorted(set(
                            msg for _, msg in outcomes if msg
                        )))
                    ))

                    reset(kind)

                # Broken checkout must have neither locking
                # nor the database-level safety-net index.
                query(
                    admin,
                    'ALTER TABLE LOAN '
                    'DROP INDEX uq_one_open_loan'
                )

                for kind in ('checkout', 'ebook'):
                    run('broken', kind, 1)

                # Restore D3 before testing the safe implementation.
                query(
                    admin,
                    'ALTER TABLE LOAN '
                    'ADD UNIQUE INDEX uq_one_open_loan (open_copy)'
                )

                for kind in ('checkout', 'ebook'):
                    for trial in range(1, REPEATS + 1):
                        run('safe', kind, trial)

        finally:
            if old is None:
                os.environ.pop('DB_NAME', None)
            else:
                os.environ['DB_NAME'] = old

            query(source, f'DROP DATABASE IF EXISTS `{clone}`')

            print(
                'Removed disposable database:',
                clone,
                flush=True
            )

            with (ROOT / 'd4_results.csv').open(
                'w', newline='', encoding='utf-8'
            ) as f:

                writer = csv.writer(f)

                writer.writerow([
                    'mode',
                    'operation',
                    'trial',
                    'requests',
                    'success',
                    'rejected',
                    'errors',
                    'active_records',
                    'copy_status',
                    'pass',
                    'messages'
                ])

                writer.writerows(results)

    print('Saved d4_results.csv')

    if len(results) != 22 or not all(r[9] for r in results):
        raise SystemExit(
            'D4 verification failed; inspect results above.'
        )

    print(
        'D4 PASS: both broken races reproduced; '
        'all 20 safe trials passed.'
    )


if __name__ == '__main__':
    main()
