# --------------------------------------------------
# Migration 019 - House Documents.py
#
# B7. Standalone. No SQLAlchemy, no app imports, no
# edits to the running program. Backs up first, then adds
# to the existing documents table what a house document
# needs:
#
#   house_id    which house it belongs to
#   place_id    which room (empty = whole-property)
#   device_id   which device (empty = room-level)
#   why         New | Repair | free text
#   kind        Manual | Receipt | Photo | Warranty | ...
#   doc_year    the year quoted in the filename
#   given_name  the descriptive end of the filename
#
# All additive and nullable: no column is renamed, no table
# rebuilt, no existing row rewritten. Vehicle documents are
# untouched and keep their domain.
#
# Safe to run twice: 019 is skipped if already recorded.
# --------------------------------------------------

import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime


def _unique(path):
    """Never overwrite an existing backup."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base}-{n}{ext}"):
        n += 1
    return f"{base}-{n}{ext}"


def find_db():
    """
    Locate maintainhub.db without any hardcoded path.
    """
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".db"):
        return sys.argv[1]

    here = os.path.dirname(os.path.abspath(__file__))
    backend = _find_backend_root(here)

    if backend:
        for fn_name in ("get_db_path", "get_database_path",
                        "get_database_file", "get_db_file"):
            fn = _app_getter(backend, fn_name)
            if fn:
                try:
                    p = fn()
                    if p and os.path.isfile(p):
                        return p
                except Exception:
                    pass

        for fn_name in ("get_house_data_folder", "get_app_data_folder",
                        "get_data_folder", "get_user_data_folder"):
            fn = _app_getter(backend, fn_name)
            if fn:
                try:
                    folder = fn()
                    for parts in (("Database", "maintainhub.db"),
                                  ("App Data", "Database", "maintainhub.db"),
                                  ("maintainhub.db",)):
                        p = os.path.join(folder, *parts)
                        if os.path.isfile(p):
                            return p
                except Exception:
                    pass

    d = here
    while True:
        for parts in (("YourDataFolder", "App Data", "Database", "maintainhub.db"),
                      ("App Data", "Database", "maintainhub.db"),
                      ("Database", "maintainhub.db"),
                      ("maintainhub.db",)):
            p = os.path.join(d, *parts)
            if os.path.isfile(p):
                return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _find_backend_root(start):
    """Walk up to the folder holding App/System/backend."""
    d = start
    while True:
        p = os.path.join(d, "App", "System", "backend")
        if os.path.isdir(p):
            return p
        if os.path.isfile(os.path.join(d, "helpers", "app_paths.py")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _app_getter(backend, name):
    """Import helpers.app_paths and return the named getter, or None."""
    try:
        if backend not in sys.path:
            sys.path.insert(0, backend)
        mod = __import__("helpers.app_paths", fromlist=["app_paths"])
        return getattr(mod, name, None)
    except Exception:
        return None


def find_house_folder_root():
    """
    Where houses live on disk: YourDataFolder/House

    The app's own resolver is asked first. Everything
    falls back to walking down from the database, so
    nothing here depends on a drive letter.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    backend = _find_backend_root(here)

    if backend:
        for fn_name in ("get_house_data_folder", "get_houses_data_folder",
                        "get_house_folder"):
            fn = _app_getter(backend, fn_name)
            if fn:
                try:
                    folder = fn()
                    if folder and os.path.isdir(folder):
                        return folder
                except Exception:
                    pass

    # YourDataFolder sits next to App/, so walk up from whichever
    # we found and look down from there.
    bases = []
    if backend:
        bases.append(backend)
    bases.append(here)

    for base in bases:
        d = base
        while True:
            for parts in (("YourDataFolder", "House"),
                          ("YourDataFolder", "Houses"),
                          ("House",),
                          ("Houses",)):
                p = os.path.join(d, *parts)
                if os.path.isdir(p):
                    return p
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent

    return None


DB = find_db()

if not DB:
    print("Could not find maintainhub.db in this folder or any parent.")
    print("Pass the path as an argument if it lives elsewhere.")
    raise SystemExit(1)

MIGRATION_ID = "019"
MIGRATION_NAME = "house_documents"

NEW_COLUMNS = [
    ("house_id", "INTEGER"),
    ("place_id", "INTEGER"),
    ("device_id", "INTEGER"),
    ("why", "TEXT"),
    ("kind", "TEXT"),
    ("doc_year", "TEXT"),
    ("given_name", "TEXT"),
]

INDEXES = [
    ("ix_documents_house_id", "documents(house_id)"),
    ("ix_documents_device_id", "documents(device_id)"),
]


def table_exists(connection, name):
    return connection.execute(
        "SELECT COUNT(*) FROM sqlite_master "
        "WHERE type='table' AND name=?", (name,)
    ).fetchone()[0] > 0


def columns_of(connection, table):
    return [row[1] for row in connection.execute(
        "PRAGMA table_info({})".format(table))]


def main():

    if not os.path.exists(DB):
        print("Database not found:")
        print("  " + str(DB))
        return 1

    print("database: {:,} bytes".format(os.path.getsize(DB)))

    probe = sqlite3.connect(DB)
    try:
        if not table_exists(probe, "documents"):
            print("")
            print("FAILED: documents table is missing.")
            print("Is this the right database?")
            return 1
        if not table_exists(probe, "schema_migrations"):
            print("")
            print("FAILED: schema_migrations table is missing.")
            print("Run the earlier migrations first.")
            return 1
        applied = [row[0] for row in probe.execute(
            "SELECT migration_id FROM schema_migrations")]
        existing = columns_of(probe, "documents")
    finally:
        probe.close()

    if MIGRATION_ID in applied:
        print("019 already recorded - nothing to do, no backup made")
        print("documents columns:", len(existing))
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = _unique(str(DB) + ".pre019-" + stamp + ".bak")
    shutil.copy2(DB, backup)
    print("backup written:", os.path.basename(backup),
          "({:,} bytes)".format(os.path.getsize(backup)))

    connection = sqlite3.connect(DB)

    try:

        for column, column_type in NEW_COLUMNS:
            if column in existing:
                print("documents.{} already there".format(column))
                continue
            connection.execute(
                "ALTER TABLE documents ADD COLUMN {} {}".format(column, column_type)
            )
            print("added documents.{}".format(column))

        for index_name, target in INDEXES:
            connection.execute(
                "CREATE INDEX IF NOT EXISTS {} ON {}".format(index_name, target)
            )
            print("index:", index_name)

        connection.execute(
            "INSERT INTO schema_migrations "
            "(migration_id, migration_name, applied_at) "
            "VALUES (?, ?, ?)",
            (MIGRATION_ID, MIGRATION_NAME,
             datetime.now().strftime("%Y-%m-%d"))
        )

        connection.commit()

        print("")
        columns = columns_of(connection, "documents")
        print("documents: {} columns".format(len(columns)))
        print("")

        print("documents by domain:")
        for domain, count in connection.execute(
            "SELECT domain, COUNT(*) FROM documents "
            "GROUP BY domain ORDER BY domain"
        ):
            print("  {:<12} {}".format(domain or "(none)", count))

        migrations = connection.execute(
            "SELECT migration_id FROM schema_migrations ORDER BY migration_id"
        ).fetchall()
        print("")
        print("migrations:", [m[0] for m in migrations])

        integrity = connection.execute(
            "PRAGMA integrity_check").fetchone()[0]
        print("integrity:", integrity)
        print("")

        if integrity == "ok":
            print("OK")
            return 0

        print("INTEGRITY CHECK FAILED - restore the backup:")
        print("  " + backup)
        return 1

    except Exception as exc:
        connection.rollback()
        print("")
        print("FAILED:", exc)
        print("Database unchanged. Backup:", backup)
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
