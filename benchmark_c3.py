"""Reproduce the Part C2 baseline. Run from the project directory."""
import argparse
import csv
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
from statistics import median
from time import perf_counter_ns
from uuid import uuid4

import mysql.connector

import db


ROOT = Path(__file__).resolve().parent
NUM_RUNS = 5
REFERENCE_DATE = date(2026, 11, 18)
ACTUAL = re.compile(r"\(actual time=[\d.e+-]+\.\.([\d.e+-]+) rows=([\d.e+-]+) loops=(\d+)\)", re.I)
ESTIMATE = re.compile(r"\(cost=[^)]*?\brows=([\d.e+-]+)\)", re.I)
INDEXES = """
SELECT TABLE_NAME, INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME
FROM information_schema.STATISTICS
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX
"""


def rows(connection, sql, params=None):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def one(connection, sql, params=None):
    return rows(connection, sql, params)[0]


def index_signature(connection):
    return [(table.lower(), key.lower(), non_unique, order, column.lower())
            for table, key, non_unique, order, column in rows(connection, INDEXES)]


def collect_dataset(connection):
    names = [name for (name,) in rows(connection, "SHOW TABLES")]
    counts = {name: one(connection, f"SELECT COUNT(*) FROM `{name}`")[0] for name in names}
    version, now, today, session_zone, system_zone, isolation = one(connection, """
        SELECT VERSION(), NOW(), CURRENT_DATE, @@session.time_zone,
               @@system_time_zone, @@transaction_isolation
    """)
    active, overdue_at_seed, overdue_today, seed_late = one(connection, """
        SELECT SUM(Return_Date IS NULL),
               SUM(Return_Date IS NULL AND Due_Date < %s),
               SUM(Return_Date IS NULL AND Due_Date < %s),
               SUM(Loan_ID <= 500000 AND Return_Date > Due_Date)
        FROM LOAN
    """, (REFERENCE_DATE, today))
    return {
        "version": version, "timestamp": now, "date": today,
        "session_time_zone": session_zone, "server_system_time_zone": system_zone,
        "session_isolation": isolation, "counts": counts, "active": int(active),
        "seed_reference_date": REFERENCE_DATE, "overdue_at_seed_date": int(overdue_at_seed),
        "overdue_at_benchmark_date": int(overdue_today), "late_returns_seed_rows": int(seed_late),
    }


def snapshot(source, clone, source_name):
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    tables = re.findall(r"(?m)^CREATE TABLE (\w+)", schema)
    schema = re.sub(r"(?m)^CREATE DATABASE.*;\n|^USE pinecrest_library;\n", "", schema)
    with clone.cursor() as cursor:
        cursor.execute(schema)
        for _, result in cursor.fetchsets():
            list(result)
    if index_signature(clone) != index_signature(source):
        raise RuntimeError("Configured database indexes differ from the baseline schema.")
    clone.rollback()
    clone.start_transaction(isolation_level="READ COMMITTED")
    with clone.cursor() as cursor:
        for table in tables:
            cursor.execute(f"SELECT * FROM `{source_name}`.`{table}` LIMIT 0")
            source_columns = cursor.column_names
            cursor.fetchall()
            cursor.execute(f"SELECT * FROM `{table}` LIMIT 0")
            clone_columns = cursor.column_names
            cursor.fetchall()
            if {c.lower() for c in source_columns} != {c.lower() for c in clone_columns}:
                raise RuntimeError(f"Configured database columns differ for {table}.")
            columns = ", ".join(f"`{column}`" for column in clone_columns)
            cursor.execute(f"""
                INSERT INTO `{table}` ({columns})
                SELECT {columns} FROM `{source_name}`.`{table}`
            """)
    clone.commit()


class TraceCursor:
    def __init__(self, cursor, trace):
        self.cursor = cursor
        self.trace = trace

    def execute(self, sql, params=None):
        # Some app operations extend their parameter dictionary after execute.
        bound = dict(params) if isinstance(params, dict) else tuple(params or ())
        self.trace.append((sql.strip(), bound))
        return self.cursor.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self.cursor, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self.cursor.__exit__(*exc)


class TraceConnection:
    """Capture app SQL and replace its commit with rollback during discovery."""
    def __init__(self, connection):
        self.connection = connection
        self.trace = []

    def cursor(self, **kwargs):
        return TraceCursor(self.connection.cursor(**kwargs), self.trace)

    def commit(self):
        self.connection.rollback()

    def __getattr__(self, name):
        return getattr(self.connection, name)


def workload(connection, today):
    isbn, isbn_catalog = one(connection, """
        SELECT b.ISBN, b.Catalog_ID
        FROM BOOK b
        WHERE b.Catalog_ID >= 20000 AND EXISTS (
            SELECT 1 FROM CREATED_BY cb WHERE cb.Catalog_ID = b.Catalog_ID
        )
        ORDER BY b.Catalog_ID LIMIT 1
    """)
    keyword, genre, language, month = "the", "Science", "English", "2025-10"
    candidate = one(connection, """
        SELECT l.Card_Number, COUNT(l.Return_Date) AS History_Count
        FROM LOAN l JOIN PATRON p USING (Card_Number)
        JOIN MEMBERSHIP_RULES r USING (Membership_Type)
        WHERE p.Email LIKE 'patron%@example.com'
        GROUP BY l.Card_Number, r.Max_Loans
        HAVING SUM(l.Return_Date IS NULL) BETWEEN 1 AND r.Max_Loans - 1
           AND COUNT(l.Return_Date) >= 20
        ORDER BY ABS(COUNT(l.Return_Date) - 30), l.Card_Number LIMIT 1
    """)
    card, history_count = candidate
    catalog, copy = one(connection, """
        SELECT c.Catalog_ID, c.Copy_Number FROM COPY c
        WHERE c.Status = 'Available' AND c.Acquisition_Date <= %s
          AND c.Catalog_ID >= 20000
          AND EXISTS (
              SELECT 1 FROM LOAN l WHERE l.Catalog_ID = c.Catalog_ID
                AND l.Copy_Number = c.Copy_Number AND l.Return_Date IS NOT NULL
          )
          AND NOT EXISTS (
              SELECT 1 FROM LOAN l WHERE l.Catalog_ID = c.Catalog_ID
                AND l.Copy_Number = c.Copy_Number AND l.Return_Date IS NULL
          )
        ORDER BY c.Catalog_ID, c.Copy_Number LIMIT 1
    """, (today,))
    employee = one(connection, "SELECT MIN(Employee_ID) FROM STAFF")[0]
    loan, return_card, return_catalog, return_copy, due = one(connection, """
        SELECT l.Loan_ID, l.Card_Number, l.Catalog_ID, l.Copy_Number, l.Due_Date
        FROM LOAN l JOIN COPY c USING (Catalog_ID, Copy_Number)
        WHERE l.Return_Date IS NULL AND l.Due_Date < %s AND c.Status = 'Checked Out'
        ORDER BY l.Due_Date, l.Loan_ID LIMIT 1
    """, (today,))
    month_start, month_end = db.month_bounds(month)
    month_count = one(connection, """
        SELECT COUNT(*) FROM LOAN WHERE Checkout_Date >= %s AND Checkout_Date < %s
    """, (month_start, month_end))[0]
    genre_count = one(connection, """
        SELECT COUNT(*) FROM LOAN l JOIN MATERIAL m USING (Catalog_ID) WHERE m.Genre = %s
    """, (genre,))[0]
    if not month_count or not genre_count:
        raise RuntimeError("Selected month and genre must have borrowing activity.")
    connection.rollback()
    return [
        ("Exact ISBN catalog", {"isbn": isbn, "catalog_id": isbn_catalog, "page": 1, "sort": "title ASC"},
         lambda c: db.load_catalog(c, {"isbn": isbn})),
        ("Keyword catalog", {"keyword": keyword, "genre": genre, "language": language,
                            "page": 1, "sort": "publication year DESC"},
         lambda c: db.load_catalog(c, {"title": keyword, "genre": genre, "language": language,
                                       "sort": "year", "direction": "desc"})),
        ("Checkout transaction", {"card": card, "catalog_id": catalog, "copy": copy,
                                  "employee": employee, "database_date": today},
         lambda c: db.checkout_copy(c, employee, card, catalog, copy)),
        ("Return transaction", {"loan": loan, "card": return_card, "catalog_id": return_catalog,
                                "copy": return_copy, "due": due, "database_date": today},
         lambda c: db.return_copy(c, loan)),
        ("Patron dashboard", {"card": card, "history_count": history_count, "history_page": 1},
         lambda c: db.patron_loan_dashboard(c, card, "1")),
        ("Staff overdue report", {"database_date": today, "page": 1, "limit": 20},
         lambda c: db.overdue_report(c, "1")),
        ("Monthly top 10", {"month": month, "start": month_start, "end_exclusive": month_end,
                           "qualifying_loans": month_count},
         lambda c: db.top_borrowed_report(c, month)),
        ("Genre by membership", {"genre": genre, "qualifying_loans": genre_count},
         lambda c: db.genre_membership_report(c, genre)),
    ]


LABELS = [
    ("Genre choices", "Language choices", "Timestamp", "Match count", "Result page",
     "Creator details", "Subtype and availability"),
    ("Genre choices", "Language choices", "Timestamp", "Match count", "Result page",
     "Creator details", "Subtype and availability"),
    ("Patron lock", "Copy lock", "Membership lock", "Other active loan", "Patron active count",
     "Database date", "Insert loan", "Set copy checked out", "Read title"),
    ("Read loan keys", "Patron lock", "Copy lock", "Loan lock", "Other active loan",
     "Membership lock", "Database date", "Update return and fine", "Set copy available", "Read title"),
    ("Patron and membership", "Database date", "Loan summary", "Current loans", "History page"),
    ("Database date", "Overdue count", "Overdue page", "Patron phones"),
    ("Top 10 ranking and material joins",),
    ("Genre choices", "Genre aggregates and membership totals"),
]


def write_json(path, value):
    path.write_text(json.dumps(value, default=str, indent=2) + "\n", encoding="utf-8")


def table_access(plan):
    return " / ".join(
        f"{row['table'] or row['Extra'] or '?'} {row['type'] or '-'} "
        f"{row['key'] or '-'} ({row['rows'] if row['rows'] is not None else '-'})"
        for row in plan
    )


def measure(connection, output, statement):
    sql, params = statement["sql"], statement["parameters"]
    write = sql.split()[0].upper() in {"INSERT", "UPDATE"}
    locking = bool(re.search(r"FOR (UPDATE|SHARE)\s*$", sql, re.I))
    classic = []
    explain_error = None
    connection.start_transaction(isolation_level="READ COMMITTED" if write or locking else "REPEATABLE READ",
                                 readonly=not (write or locking))
    try:
        with connection.cursor(dictionary=True) as cursor:
            try:
                cursor.execute("EXPLAIN FORMAT=TRADITIONAL " + sql, params)
                classic = cursor.fetchall()
            except mysql.connector.Error as exc:
                if not write:
                    raise
                explain_error = str(exc)
    finally:
        connection.rollback()

    output["classic"].append({**statement, "plan": classic, "error": explain_error})
    tree_runs = []
    times = []
    actual_counts = []
    estimated = None
    analysis_error = None
    basis = "Client execute (DML, rollback)"
    for _ in range(NUM_RUNS):
        connection.start_transaction(
            isolation_level="READ COMMITTED" if write or locking else "REPEATABLE READ",
            readonly=not (write or locking),
        )
        try:
            with connection.cursor() as cursor:
                if not write and analysis_error is None:
                    try:
                        cursor.execute("EXPLAIN ANALYZE " + sql, params)
                        tree = cursor.fetchone()[0]
                    except mysql.connector.Error as exc:
                        if exc.errno not in (1064, 1235, 1295):
                            raise
                        analysis_error = str(exc)
                    else:
                        tree_runs.append(tree)
                        root = tree.splitlines()[0]
                        actual = ACTUAL.search(root)
                        if not actual:
                            raise RuntimeError(f"Missing iterator timing for {statement['id']}: {root}")
                        elapsed, actual_rows, loops = actual.groups()
                        assert int(loops) == 1, root
                        times.append(float(elapsed))
                        actual_counts.append(float(actual_rows))
                        estimate = ESTIMATE.search(root)
                        estimated = float(estimate[1]) if estimate else None
                        basis = "Server root iterator"
                        continue
                start = perf_counter_ns()
                cursor.execute(sql, params)
                if cursor.with_rows:
                    actual_counts.append(len(cursor.fetchall()))
                else:
                    actual_counts.append(cursor.rowcount)
                times.append((perf_counter_ns() - start) / 1_000_000)
                if not write:
                    basis = "Client execute and fetch (SELECT)"
        finally:
            connection.rollback()

    if len(set(actual_counts)) != 1 or (tree_runs and len(tree_runs) != NUM_RUNS):
        raise RuntimeError(f"Inconsistent benchmark trials: {statement['id']}.")
    output["trees"].append({"id": statement["id"], "runs": tree_runs, "unsupported": analysis_error,
                            "reason": "DML measured separately" if write else None})
    return {
        "id": statement["id"], "operation": statement["operation"], "statement": statement["label"],
        "access_key_table_estimates": table_access(classic),
        "root_estimated_rows": estimated,
        "actual_output_or_affected_rows": actual_counts[0],
        "basis": basis, "median_ms": median(times),
        **{f"run_{index}_ms": value for index, value in enumerate(times, 1)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for benchmark artifacts")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    results = {"classic": [], "trees": []}
    timings = []
    clone_name = f"pinecrest_c2_{uuid4().hex}"
    source_setting = os.environ.get("DB_NAME")
    with db.connect() as source:
        source_name = one(source, "SELECT DATABASE()")[0]
        if not re.fullmatch(r"[\w]+", source_name):
            raise ValueError("Expected a project database name with letters, digits, or underscores.")
        starting_data = collect_dataset(source)
        print(f"Copying {source_name} into disposable {clone_name}", flush=True)
        with source.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE `{clone_name}`")
        try:
            os.environ["DB_NAME"] = clone_name
            with db.connect() as clone:
                assert one(clone, "SELECT DATABASE()")[0] == clone_name
                clone.rollback()
                snapshot(source, clone, source_name)
                with clone.cursor() as cursor:
                    cursor.execute(
                        (ROOT / "indexes.sql").read_text(encoding="utf-8")
                    )
                    for _, result in cursor.fetchsets():
                        list(result)

                clone.commit()
                data = collect_dataset(clone)

                for key in ("counts", "active", "overdue_at_seed_date", "late_returns_seed_rows"):
                    if starting_data[key] != data[key]:
                        raise RuntimeError(f"Source changed during snapshot: {key}. Retry during a quiet period.")
                if data["active"] != 30000 or data["overdue_at_seed_date"] != 25000 or data["late_returns_seed_rows"] != 23426:
                    raise RuntimeError("The snapshot does not have the expected current A2 loan characteristics.")
                data.update({
                    "source": source_name, "snapshot": clone_name,
                    "index_signature": index_signature(clone),
                    "db_py_sha256": hashlib.sha256((ROOT / "db.py").read_bytes()).hexdigest(),
                    "schema_sql_sha256": hashlib.sha256((ROOT / "schema.sql").read_bytes()).hexdigest(),
                    "generator_sha256": hashlib.sha256((ROOT / "generate_data.py").read_bytes()).hexdigest(),
                })
                clone.rollback()
                operations = workload(clone, data["date"])
                data["operations"] = [
                    {"number": index, "name": name, "parameters": params}
                    for index, (name, params, _) in enumerate(operations, 1)
                ]
                write_json(args.output / "environment.json", data)
                for index, (name, _, run) in enumerate(operations, 1):
                    traced = TraceConnection(clone)
                    try:
                        run(traced)
                    finally:
                        clone.rollback()
                    labels = LABELS[index - 1]
                    if len(labels) != len(traced.trace):
                        raise RuntimeError(f"Operation {index} changed or did not reach its expected queries.")
                    for step, ((sql, params), label) in enumerate(zip(traced.trace, labels), 1):
                        statement = {"id": f"{index}.{step}", "operation": name,
                                     "label": label, "sql": sql, "parameters": params}
                        timings.append(measure(clone, results, statement))
                    print(f"Measured {name}: {len(labels)} statements", flush=True)
        finally:
            if source_setting is None:
                os.environ.pop("DB_NAME", None)
            else:
                os.environ["DB_NAME"] = source_setting
            with source.cursor() as cursor:
                cursor.execute(f"DROP DATABASE `{clone_name}`")
            write_json(args.output / "explain.json", results["classic"])
            write_json(args.output / "explain_analyze.json", results["trees"])
            if timings:
                with (args.output / "timings.csv").open("w", newline="", encoding="utf-8") as file:
                    writer = csv.DictWriter(file, fieldnames=timings[0])
                    writer.writeheader()
                    writer.writerows(timings)


if __name__ == "__main__":
    main()
