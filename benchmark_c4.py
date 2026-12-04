
"""C4: measure insert costs in an isolated copy; no writes to live tables."""
import csv
import os
import re
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

import db
from benchmark_c2 import rows, one, index_signature

ROOT = Path(__file__).resolve().parent

INDEXES = {
    'idx_loan_checkout_catalog': 'Checkout_Date, Catalog_ID',
    'idx_loan_return_due': 'Return_Date, Due_Date',
    'idx_loan_card_return': 'Card_Number, Return_Date',
    'idx_loan_catalog_card': 'Catalog_ID, Card_Number',
}

COLUMNS = ('Checkout_Date, Due_Date, Return_Date, Fine_Amount, '
           'Employee_ID, Card_Number, Catalog_ID, Copy_Number')


def main():
    output = ROOT / 'c4_results.csv'
    measurements = []
    clone_name = 'pinecrest_c4_' + uuid4().hex

    with db.connect() as source:
        version, comment, port = one(
            source,
            'SELECT VERSION(), @@version_comment, @@port'
        )

        print(f'Server: {version} ({comment}), port {port}', flush=True)

        source_name = one(source, 'SELECT DATABASE()')[0]

        if not re.fullmatch(r'\w+', source_name):
            raise ValueError('Unexpected database name')

        old_setting = os.environ.get('DB_NAME')

        with source.cursor() as cur:
            cur.execute(f'CREATE DATABASE `{clone_name}`')

        try:
            os.environ['DB_NAME'] = clone_name

            with db.connect() as clone:
                print(f'Copying data into {clone_name}', flush=True)

                schema = (ROOT / 'schema.sql').read_text(encoding='utf-8')
                tables = re.findall(r'(?m)^CREATE TABLE (\w+)', schema)

                schema = re.sub(
                    r'(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n',
                    '',
                    schema
                )

                with clone.cursor() as cur:
                    cur.execute(schema)

                    for _, result in cur.fetchsets():
                        list(result)

                    for table in tables:
                        # Exclude generated columns such as open_copy.
                        cur.execute(
                            f"SHOW COLUMNS FROM `{source_name}`.`{table}`"
                        )

                        columns = [
                            row[0]
                            for row in cur.fetchall()
                            if 'GENERATED' not in row[5].upper()
                        ]

                        cols = ', '.join(f'`{c}`' for c in columns)

                        cur.execute(
                            f'INSERT INTO `{table}` ({cols}) '
                            f'SELECT {cols} '
                            f'FROM `{source_name}`.`{table}`'
                        )

                clone.commit()

                initial = one(clone, 'SELECT COUNT(*) FROM LOAN')[0]

                if initial != 500000:
                    raise RuntimeError(
                        f'Expected 500000 loans, got {initial}'
                    )

                batch = rows(
                    clone,
                    f'SELECT {COLUMNS} FROM LOAN '
                    'WHERE Return_Date IS NOT NULL '
                    'ORDER BY Loan_ID LIMIT 10000'
                )

                if len(batch) != 10000:
                    raise RuntimeError('Not enough returned loans')

                clone.commit()

                sql = (
                    f'INSERT INTO LOAN ({COLUMNS}) '
                    'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)'
                )

                for mode in ('baseline', 'indexed'):

                    if mode == 'indexed':
                        with clone.cursor() as cur:
                            for name, cols in INDEXES.items():
                                cur.execute(
                                    f'CREATE INDEX {name} '
                                    f'ON LOAN ({cols})'
                                )

                        clone.commit()

                    print(
                        f'\n{mode} loan indexes:',
                        [
                            r for r in index_signature(clone)
                            if r[0] == 'loan'
                        ],
                        flush=True
                    )

                    clone.rollback()
                    times = []

                    for run in range(1, 4):
                        try:
                            with clone.cursor() as cur:
                                start = perf_counter()

                                for offset in range(0, len(batch), 1000):
                                    cur.executemany(
                                        sql,
                                        batch[offset:offset + 1000]
                                    )

                                elapsed = (perf_counter() - start) * 1000

                            assert one(
                                clone,
                                'SELECT COUNT(*) FROM LOAN'
                            )[0] == initial + 10000

                        finally:
                            clone.rollback()

                        assert one(
                            clone,
                            'SELECT COUNT(*) FROM LOAN'
                        )[0] == initial

                        clone.rollback()

                        times.append(elapsed)
                        measurements.append(
                            (mode, run, round(elapsed, 3))
                        )

                        print(
                            f'{mode} run {run}: {elapsed:.3f} ms',
                            flush=True
                        )

                    measurements.append(
                        (mode, 'median', round(median(times), 3))
                    )

                    print(
                        f'{mode} median: {median(times):.3f} ms',
                        flush=True
                    )

                print('\nC4(b): Return_Date selectivity')

                total, opened, distinct_dates = one(
                    clone,
                    'SELECT COUNT(*), SUM(Return_Date IS NULL), '
                    'COUNT(DISTINCT Return_Date) FROM LOAN'
                )

                print(
                    f'Total: {total}; NULL: {opened}; '
                    f'returned: {total - opened}; '
                    f'distinct non-NULL dates: {distinct_dates}'
                )

                print(
                    f'Returned percentage: '
                    f'{100 * (total - opened) / total:.2f}%'
                )

                print(
                    'Existing composite index begins with Return_Date; '
                    'a separate Return_Date index is a potentially '
                    'redundant candidate.'
                )

                clone.rollback()

        finally:
            if old_setting is None:
                os.environ.pop('DB_NAME', None)
            else:
                os.environ['DB_NAME'] = old_setting

            with source.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS `{clone_name}`')

            print(f'Removed disposable database {clone_name}')

    with output.open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['mode', 'run', 'elapsed_ms'])
        writer.writerows(measurements)

    print(f'Wrote {output.name}')


if __name__ == '__main__':
    main()
