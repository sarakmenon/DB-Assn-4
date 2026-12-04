"""C5: compare original and rewritten report SQL on the indexed database.
Read-only; no schema or data changes. Run from the project directory.
"""
import csv
import json
import re
from pathlib import Path
from statistics import median

import db


OVERDUE_ORIGINAL = """
SELECT l.Loan_ID, l.Catalog_ID, l.Copy_Number, l.Checkout_Date, l.Due_Date,
       m.Title, p.Card_Number, p.F_Name, p.L_Name, p.Email, p.Street, p.Zip,
       z.City, z.State, p.Membership_Type,
       DATEDIFF(%(today)s, l.Due_Date) AS overdue_days,
       DATEDIFF(%(today)s, l.Due_Date) * r.Daily_Fine_Rate AS accrued_fine
FROM LOAN l
JOIN MATERIAL m ON m.Catalog_ID = l.Catalog_ID
JOIN PATRON p ON p.Card_Number = l.Card_Number
JOIN ZIP_INFO z ON z.Zip = p.Zip
JOIN MEMBERSHIP_RULES r ON r.Membership_Type = p.Membership_Type
WHERE l.Return_Date IS NULL AND l.Due_Date < %(today)s
ORDER BY l.Due_Date ASC, l.Loan_ID ASC
LIMIT %(limit)s OFFSET %(offset)s
"""


OVERDUE_REWRITE = """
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


GENRE_ORIGINAL = """
SELECT r.Membership_Type, COALESCE(t.loan_count, 0) AS loan_count,
       SUM(COALESCE(t.loan_count, 0)) OVER () AS total
FROM MEMBERSHIP_RULES r
LEFT JOIN (
    SELECT p.Membership_Type, COUNT(*) AS loan_count
    FROM MATERIAL m
    JOIN LOAN l ON l.Catalog_ID = m.Catalog_ID
    JOIN PATRON p ON p.Card_Number = l.Card_Number
    WHERE m.Genre = %s
    GROUP BY p.Membership_Type
) AS t ON t.Membership_Type = r.Membership_Type
ORDER BY loan_count DESC, r.Membership_Type ASC
"""


GENRE_REWRITE = """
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


def fetch(cur, sql, params=None):
    cur.execute(sql, params)
    return cur.fetchall()


def root_time(plan):
    match = re.search(
        r'actual time=[0-9.eE+-]+\.\.([0-9.eE+-]+)',
        plan
    )

    if not match:
        raise RuntimeError(
            'Could not parse EXPLAIN ANALYZE root timing: ' + plan
        )

    return float(match.group(1))


def main():
    out = Path('c5_results')
    out.mkdir(exist_ok=True)

    results, plans = [], []

    with db.connect() as conn:

        conn.start_transaction(
            isolation_level='REPEATABLE READ',
            readonly=True
        )

        with conn.cursor() as cur:

            version, comment, port, database = fetch(
                cur,
                'SELECT VERSION(), @@version_comment, @@port, DATABASE()'
            )[0]

            print(
                f'Server: {version} ({comment}), port {port}',
                flush=True
            )
            print(f'Database: {database}', flush=True)

            today = fetch(cur, 'SELECT CURRENT_DATE()')[0][0]

            print(f'Benchmark date: {today}', flush=True)

            metadata = {
                'server_version': version,
                'version_comment': comment,
                'port': port,
                'database': database,
                'benchmark_date': today,
                'isolation_level': 'REPEATABLE READ',
                'timing_method': 'EXPLAIN ANALYZE root iterator',
                'repetitions': 5
            }

            indexes = fetch(
                cur,
                """
                SELECT TABLE_NAME, INDEX_NAME,
                       SEQ_IN_INDEX, COLUMN_NAME
                FROM information_schema.STATISTICS
                WHERE TABLE_SCHEMA = DATABASE()
                ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX
                """
            )

            names = {row[1].lower() for row in indexes}

            required = {
                'idx_loan_checkout_catalog',
                'idx_loan_return_due',
                'idx_loan_card_return',
                'idx_loan_catalog_card',
                'idx_material_genre_lang_year',
                'idx_material_title_fulltext'
            }

            if not required <= names:
                raise RuntimeError(
                    'Missing C3 indexes: ' + str(required - names)
                )

            print('All six C3 indexes verified.', flush=True)

            cases = [
                (
                    'Overdue page',
                    OVERDUE_ORIGINAL,
                    OVERDUE_REWRITE,
                    {'today': today, 'limit': 20, 'offset': 0}
                ),
                (
                    'Genre by membership',
                    GENRE_ORIGINAL,
                    GENRE_REWRITE,
                    ('Science',)
                ),
            ]

            for name, original, rewritten, params in cases:

                if ' '.join(original.split()) == ' '.join(rewritten.split()):
                    raise RuntimeError(
                        f'{name}: original and rewritten SQL are identical'
                    )

                variants = {
                    'original': original,
                    'rewritten': rewritten
                }

                old_rows = fetch(cur, original, params)
                new_rows = fetch(cur, rewritten, params)

                if old_rows != new_rows:
                    raise RuntimeError(
                        f'{name}: result mismatch; do not adopt rewrite'
                    )

                if not old_rows:
                    raise RuntimeError(f'{name}: empty test result')

                if (
                    name == 'Genre by membership'
                    and not any(row[1] for row in old_rows)
                ):
                    raise RuntimeError('Science has no matching loans')

                print(
                    f'\n{name}: identical results ({len(old_rows)} rows)',
                    flush=True
                )

                times = {key: [] for key in variants}
                explain = {}

                for key, sql in variants.items():
                    explain[key] = fetch(
                        cur, 'EXPLAIN ' + sql, params
                    )

                    # Warm-up execution
                    fetch(cur, 'EXPLAIN ANALYZE ' + sql, params)

                for run in range(5):

                    order = (
                        list(variants)
                        if run % 2 == 0
                        else list(reversed(variants))
                    )

                    for key in order:

                        plan = '\n'.join(
                            str(row[0])
                            for row in fetch(
                                cur,
                                'EXPLAIN ANALYZE ' + variants[key],
                                params
                            )
                        )

                        elapsed = root_time(plan)
                        times[key].append(elapsed)

                        plans.append({
                            'query': name,
                            'variant': key,
                            'run': run + 1,
                            'sql': variants[key],
                            'parameters': params,
                            'explain': explain[key],
                            'explain_analyze': plan,
                            'root_ms': elapsed
                        })

                        print(
                            f'{key} run {run + 1}: {elapsed:.4f} ms',
                            flush=True
                        )

                before = median(times['original'])
                after = median(times['rewritten'])
                speedup = before / after if after else None

                results.append({
                    'query': name,
                    'original_ms': before,
                    'rewritten_ms': after,
                    'speedup': speedup,
                    'identical_results': True
                })

                if speedup is not None:
                    print(
                        f'Medians: {before:.4f} -> {after:.4f} ms; '
                        f'speedup: {speedup:.2f}x',
                        flush=True
                    )
                else:
                    print('Zero measured time', flush=True)

        conn.rollback()

    with (out / 'comparison.csv').open(
        'w', newline='', encoding='utf-8'
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=list(results[0])
        )
        writer.writeheader()
        writer.writerows(results)

    (out / 'plans.json').write_text(
        json.dumps(plans, indent=2, default=str),
        encoding='utf-8'
    )

    (out / 'indexes.json').write_text(
        json.dumps(indexes, indent=2, default=str),
        encoding='utf-8'
    )

    (out / 'metadata.json').write_text(
        json.dumps(metadata, indent=2, default=str),
        encoding='utf-8'
    )

    print(f'\nSaved results to {out.resolve()}')


if __name__ == '__main__':
    main()
