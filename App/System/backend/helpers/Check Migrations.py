#!/usr/bin/env python3
"""
Check Migrations - read only

Shows what the database says about itself: which
migrations it has recorded, whether the tables and
columns those migrations create are actually present,
and how much of the Service Catalog is loaded.

Nothing is written. Safe to run at any time.

Run it in a TERMINAL, not with the debugger:

    python "Check Migrations.py"

or point it at a database:

    python "Check Migrations.py" path\\to\\maintainhub.db

If it cannot find the database it prints every .db file it
saw and where it looked, instead of giving up silently.
"""

import os
import sqlite3
import sys

# Never descend into these when hunting for the database.
VERSION = "v3 (2026-12-17)"

# Never descend into these when hunting for the database.
SKIP_FOLDERS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "site-packages",
    "build",
    "dist",
}

# Names a data folder might reasonably have.
DATA_FOLDER_NAMES = (
    "YourDataFolder",
    "App Data",
    "Database",
    "data",
)


def open_ro(path):

    return sqlite3.connect(
        "file:{}?mode=ro".format(path),
        uri=True
    )


def table_names(connection):

    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type='table'"
        )
    }


def score(path):
    """
    How much does this file look like a MaintainHUB database?

    Returns (tables_count, highest_migration_id) or None if the
    file is not a readable SQLite database.
    """

    try:

        connection = open_ro(path)
        tables = table_names(connection)

        if "schema_migrations" not in tables:

            # Some other .db lying around (a cache, a sample).
            return (len(tables), "")

        highest = ""

        for row in connection.execute(
            "SELECT migration_id FROM schema_migrations"
        ):

            value = str(row[0]).zfill(6)

            if value > highest:

                highest = value

        return (len(tables), highest)

    except sqlite3.DatabaseError:

        return None

    finally:

        try:
            connection.close()
        except Exception:
            pass


def database_candidates(root):
    """
    Every .db file under root, skipping build folders.
    """

    found = []

    for folder, subfolders, filenames in os.walk(root):

        subfolders[:] = [
            name
            for name in subfolders
            if name.lower() not in SKIP_FOLDERS
            and not name.lower().startswith(("old", "backup", "archive"))
            and "removed" not in name.lower()
        ]

        for filename in filenames:

            if not filename.lower().endswith(".db"):

                continue

            found.append(os.path.join(folder, filename))

    return found


def search_roots():
    """
    Where to hunt, nearest first:

      (folder, recursive)

    recursive is True only for the script's own folder and for a
    folder that looks like the application root (it has an "App"
    folder). Walking all of the C: drive would take forever, so higher
    ancestors get a name check only.
    """

    roots = []

    here = os.path.dirname(os.path.abspath(__file__))

    folder = here

    for _ in range(8):

        looks_like_app_root = any(
            os.path.isdir(os.path.join(folder, name))
            for name in ("App", "YourDataFolder", "maintainhub")
        )

        roots.append((folder, looks_like_app_root))

        parent = os.path.dirname(folder)

        if parent == folder:

            break

        folder = parent

    started_in = os.getcwd()

    if started_in not in [path for path, _ in roots]:

        roots.append((started_in, True))

    return roots


def find_db():
    """
    Returns (path, report_lines). path is None if nothing
    convincing was found, and the report explains the search.
    """

    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".db"):

        return sys.argv[1], []

    report = []
    seen = {}

    for root, recursive in search_roots():

        if not os.path.isdir(root):

            continue

        # Cheap wins first: the obvious names, before walking.
        names = [os.path.join(root, "maintainhub.db")]

        for data_folder in DATA_FOLDER_NAMES:

            names.append(
                os.path.join(root, data_folder, "maintainhub.db")
            )

        for candidate in names:

            if os.path.isfile(candidate) and candidate not in seen:

                seen[candidate] = score(candidate)

        if not recursive:

            continue

        for path in database_candidates(root):

            if path in seen:

                continue

            seen[path] = score(path)

        # A found, convincing database ends the search at this
        # level - no need to walk further up the tree.
        good = [
            path
            for path, marks in seen.items()
            if marks and marks[1] >= "000005"
        ]

        if good:

            break

    real = [
        (path, marks)
        for path, marks in seen.items()
        if marks is not None
    ]

    if not real:

        report.append("No SQLite database files found. Looked in:")

        for root, _ in search_roots():

            report.append("  " + root)

        return None, report

    # Best candidate. A file called exactly maintainhub.db wins:
    # copies (ORG_maintainhub.db, *_before_*.db, *.bak) can be
    # newer, bigger or further along and are still not the app's
    # live database. Name first, then migration id, then tables.
    real.sort(
        key=lambda item: (
            os.path.basename(item[0]).lower() == "maintainhub.db",
            item[1][1],
            item[1][0]
        ),
        reverse=True
    )

    best_path, best_marks = real[0]

    if best_marks[1] == "":

        report.append(
            "Found .db files but none has a "
            "schema_migrations table:"
        )

        for path, marks in real:

            report.append(
                "  {:<52} {} table(s)".format(path, marks[0])
            )

        return None, report

    if len(real) > 1:

        report.append("Other databases found (this one used):")

        for path, marks in real[1:]:

            report.append(
                "  {:<52} highest migration {}".format(
                    path,
                    marks[1] or "none"
                )
            )

    return best_path, report


def known_migration_ids(db_path):
    """
    The ids db_migrations.py declares, if a copy is findable
    near the script or near the database. Empty set if not.
    """

    here = os.path.dirname(os.path.abspath(__file__))

    places = [
        os.path.join(here, "db_migrations.py"),
        os.path.join(
            here, "App", "System", "backend", "helpers",
            "db_migrations.py"
        ),
    ]

    folder = os.path.dirname(os.path.abspath(db_path))

    for _ in range(6):

        places.append(os.path.join(
            folder, "App", "System", "backend", "helpers",
            "db_migrations.py"
        ))

        parent = os.path.dirname(folder)

        if parent == folder:

            break

        folder = parent

    for place in places:

        if not os.path.isfile(place):

            continue

        try:

            text = open(place, encoding="utf-8", errors="replace").read()

        except OSError:

            continue

        marker = text.find("MIGRATIONS")

        if marker < 0:

            continue

        import re

        ids = set(
            re.findall(
                r'"id"\s*:\s*"(\d+)"',
                text[marker:]
            )
        )

        if ids:

            return ids

    return set()


def main():

    print("Check Migrations.py " + VERSION)

    path, report = find_db()

    for line in report:

        print(line)

    if not path:

        print("")
        print(
            'Run the same command from C:\\MaintainHub, or give the path:'
        )
        print('  python "Check Migrations.py" C:\\path\\to\\maintainhub.db')
        print("")
        print("If you launched this with F5, run it in the Terminal")
        print("instead. The debugger reports any exit as an exception.")
        return 1

    print("database:", path)
    print("size    : {:,} bytes".format(
        os.path.getsize(path)
    ))
    print("")

    connection = open_ro(path)

    def has_column(table, column):

        return column in [
            row[1]
            for row in connection.execute(
                "PRAGMA table_info({})".format(table)
            )
        ]

    tables = table_names(connection)

    # ----------------------------------------------
    # Recorded migrations
    # ----------------------------------------------

    print("RECORDED MIGRATIONS")

    if "schema_migrations" not in tables:

        print("  schema_migrations table is missing")

    else:

        rows = list(connection.execute(
            "SELECT migration_id, migration_name, applied_at "
            "FROM schema_migrations ORDER BY migration_id"
        ))

        for migration_id, name, applied_at in rows:

            print(
                "  {:<6} {:<34} {}".format(
                    str(migration_id or ""),
                    str(name or "(no name recorded)"),
                    str(applied_at or "")
                )
            )

        print("  " + "-" * 52)
        print("  {} recorded".format(len(rows)))

        known = known_migration_ids(path)

        if known:

            extra = [
                str(row[0])
                for row in rows
                if str(row[0]).zfill(3) not in known
            ]

            if extra:

                print("")
                print(
                    "  Recorded, but NOT in db_migrations.py: "
                    + ", ".join(extra)
                )
                print(
                    "  (applied by a one-off script, or a newer app "
                    "than the db_migrations.py next to this file)"
                )

    # ----------------------------------------------
    # What those migrations were supposed to build
    # ----------------------------------------------

    print("")
    print("SCHEMA CREATED BY 015 - 018")

    checks = [
        ("015", "service_groups table", "service_groups" in tables),
        ("015", "service_items table", "service_items" in tables),
        ("016", "places table", "places" in tables),
        ("016", "devices table", "devices" in tables),
        ("016", "device_service_records table",
         "device_service_records" in tables),
        ("017", "device_maintenance_plans table",
         "device_maintenance_plans" in tables),
        ("017", "device_service_records.service_item_id",
         "device_service_records" in tables
         and has_column("device_service_records",
                        "service_item_id")),
        ("018", "houses.folder_name",
         "houses" in tables
         and has_column("houses", "folder_name"))
    ]

    for migration_id, label, present in checks:

        print("  {:<4} {:<38} {}".format(
            migration_id,
            label,
            "present" if present else "MISSING"
        ))

    # ----------------------------------------------
    # Catalog and houses
    # ----------------------------------------------

    print("")
    print("CONTENT")

    if "service_items" in tables:

        print("  catalog items by domain:")

        for domain, count in connection.execute(
            "SELECT domain, COUNT(*) FROM service_items "
            "GROUP BY domain ORDER BY domain"
        ):

            print(
                "    {:<10} {}".format(
                    str(domain),
                    count
                )
            )

    if "service_groups" in tables:

        print("  catalog groups: {}".format(
            connection.execute(
                "SELECT COUNT(*) FROM service_groups"
            ).fetchone()[0]
        ))

    if "houses" in tables:

        print("  houses:")

        columns = [
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(houses)"
            )
        ]

        has_folder = "folder_name" in columns

        for row in connection.execute(
            "SELECT id, name"
            + (", folder_name" if has_folder else "")
            + " FROM houses ORDER BY id"
        ):

            if has_folder:

                print(
                    "    {:<4} {:<34} {}".format(
                        row[0],
                        row[1],
                        row[2] or "(no folder name)"
                    )
                )

            else:

                print(
                    "    {:<4} {}".format(
                        row[0],
                        row[1]
                    )
                )

    if "device_maintenance_plans" in tables:

        print("  maintenance plans: {}".format(
            connection.execute(
                "SELECT COUNT(*) FROM device_maintenance_plans"
            ).fetchone()[0]
        ))

    connection.close()

    return 0


if __name__ == "__main__":

    sys.exit(main())
