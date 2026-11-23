"""Preview or apply a title-only rename to the generated catalog."""
import argparse

from db import connect
from material_titles import LEGACY_TITLE, fictional_title, seed_number_for_title


def rename_titles(apply):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT DATABASE()")
        database = cursor.fetchone()[0]
        connection.start_transaction()
        cursor.execute("SELECT Catalog_ID, Genre, Title FROM MATERIAL ORDER BY Catalog_ID")
        changes = []
        seen_seeds = set()
        existing_titles = set()
        for catalog_id, genre, title in cursor.fetchall():
            existing_titles.add(title.casefold())
            seed = seed_number_for_title(title, genre)
            if seed is None:
                continue
            if seed in seen_seeds:
                raise RuntimeError(f"Duplicate generated material number {seed}; no changes applied.")
            seen_seeds.add(seed)
            if LEGACY_TITLE.fullmatch(title):
                changes.append((catalog_id, title, fictional_title(seed, genre)))

        new_titles = {new_title.casefold() for _, _, new_title in changes}
        if len(new_titles) != len(changes) or new_titles & existing_titles:
            raise RuntimeError("A replacement title collides with another title; no changes applied.")

        print(f"{database}: {len(changes):,} placeholder titles eligible for renaming.")
        for catalog_id, old_title, new_title in changes[:10]:
            print(f"{catalog_id}: {old_title} -> {new_title}")
        if not apply or not changes:
            return

        cursor.execute("""
            CREATE TEMPORARY TABLE catalog_title_updates (
                Catalog_ID INT PRIMARY KEY,
                Old_Title VARCHAR(255) NOT NULL,
                New_Title VARCHAR(255) NOT NULL
            ) ENGINE=InnoDB
        """)
        for start in range(0, len(changes), 1000):
            cursor.executemany(
                "INSERT INTO catalog_title_updates VALUES (%s, %s, %s)",
                changes[start:start + 1000],
            )
        cursor.execute("""
            UPDATE MATERIAL m JOIN catalog_title_updates u ON m.Catalog_ID = u.Catalog_ID
            SET m.Title = u.New_Title
            WHERE BINARY m.Title = BINARY u.Old_Title
        """)
        if cursor.rowcount != len(changes):
            connection.rollback()
            raise RuntimeError("Catalog titles changed during the rename; changes rolled back.")
        connection.commit()
        print(f"Updated {len(changes):,} titles.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the previewed title changes.")
    rename_titles(parser.parse_args().apply)

