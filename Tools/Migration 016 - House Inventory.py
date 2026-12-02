# --------------------------------------------------
# Migration 016 - House Inventory.py
#
# Standalone. No SQLAlchemy, no app imports, no edits
# to the running program. Backs up first, creates the
# three tables, records 016, then verifies.
#
# Safe to run twice: every statement is IF NOT EXISTS
# and 016 is skipped if it is already recorded.
# --------------------------------------------------

import os
import shutil
import sqlite3
from datetime import datetime

import os

def _unique(path):
    """Never overwrite an existing backup."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base}-{n}{ext}"):
        n += 1
    return f"{base}-{n}{ext}"


def find_db(verbose=True):
    """
    Locate maintainhub.db without any hardcoded path.

    Order:
      1. A path given on the command line.
      2. The app's own resolver, helpers/app_paths.py, if we can
         import it (no app config needed - we only call a getter).
      3. Walk up from this script looking for the known layouts.
    """
    import sys

    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".db"):
        return sys.argv[1]

    here = os.path.dirname(os.path.abspath(__file__))

    # ---- 1. ask the app ---------------------------------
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

    # ---- 2. walk up -------------------------------------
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
        # already inside the app?
        if os.path.isfile(os.path.join(d, "helpers", "app_paths.py")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _app_getter(backend, name):
    """Import helpers.app_paths and return the named getter, or None."""
    import sys
    try:
        if backend not in sys.path:
            sys.path.insert(0, backend)
        mod = __import__("helpers.app_paths", fromlist=["app_paths"])
        return getattr(mod, name, None)
    except Exception:
        return None

DB = find_db()

if not DB:
    print("Could not find maintainhub.db in this folder or any parent.")
    print("Pass the path as an argument if it lives elsewhere.")
    raise SystemExit(1)

MIGRATION_ID = "016"
MIGRATION_NAME = "house_places_devices"

TABLES = {
    "places": """
        CREATE TABLE IF NOT EXISTS places (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            parent_id INTEGER,
            name TEXT NOT NULL,
            place_type TEXT NOT NULL DEFAULT 'room',
            notes TEXT,
            archived INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (house_id) REFERENCES houses (id),
            FOREIGN KEY (parent_id) REFERENCES places (id)
        )
    """,
    "devices": """
        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            house_id INTEGER NOT NULL,
            place_id INTEGER,
            name TEXT NOT NULL,
            asset_type TEXT NOT NULL DEFAULT '',
            serial TEXT NOT NULL DEFAULT '',
            qty INTEGER NOT NULL DEFAULT 1,
            manufacturer TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            installed_on TEXT,
            warranty_expiry TEXT,
            purchase_price REAL,
            purchased_on TEXT,
            purchase_vendor TEXT NOT NULL DEFAULT '',
            notes TEXT,
            archived INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (house_id) REFERENCES houses (id),
            FOREIGN KEY (place_id) REFERENCES places (id)
        )
    """,
    "device_service_records": """
        CREATE TABLE IF NOT EXISTS device_service_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id INTEGER NOT NULL,
            house_id INTEGER NOT NULL,
            performed_on TEXT NOT NULL,
            service_item_name TEXT NOT NULL DEFAULT '',
            description TEXT,
            vendor TEXT NOT NULL DEFAULT '',
            invoice_number TEXT NOT NULL DEFAULT '',
            cost REAL,
            notes TEXT,
            FOREIGN KEY (device_id) REFERENCES devices (id),
            FOREIGN KEY (house_id) REFERENCES houses (id)
        )
    """,
}

INDEXES = [
    """CREATE UNIQUE INDEX IF NOT EXISTS idx_places_house_name
       ON places (house_id, name) WHERE archived = 0""",
    """CREATE UNIQUE INDEX IF NOT EXISTS idx_devices_serial
       ON devices (serial) WHERE serial <> '' AND archived = 0""",
    """CREATE INDEX IF NOT EXISTS idx_devices_house
       ON devices (house_id, place_id)""",
    """CREATE INDEX IF NOT EXISTS idx_service_records_device
       ON device_service_records (device_id, performed_on)""",
    """CREATE INDEX IF NOT EXISTS idx_service_records_house
       ON device_service_records (house_id, performed_on)""",
]


def main():

    if not os.path.exists(DB):
        print("Database not found:")
        print("  " + DB)
        return 1

    print("database: {:,} bytes".format(os.path.getsize(DB)))

    # ----------------------------------------------
    # Backup before anything is written
    # ----------------------------------------------

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = _unique(DB + ".pre016-" + stamp + ".bak")
    shutil.copy2(DB, backup)
    print("backup written:", os.path.basename(backup),
          "({:,} bytes)".format(os.path.getsize(backup)))

    connection = sqlite3.connect(DB)

    try:

        # ------------------------------------------
        # Already applied?
        # ------------------------------------------

        applied = [
            row[0]
            for row in connection.execute(
                "SELECT migration_id FROM schema_migrations"
            )
        ]

        if MIGRATION_ID in applied:
            print("016 already recorded - nothing to do")
            print("tables present:",
                  [t for t in TABLES if table_exists(connection, t)])
            return 0

        # ------------------------------------------
        # Create
        # ------------------------------------------

        for name, sql in TABLES.items():
            connection.execute(sql)

        for sql in INDEXES:
            connection.execute(sql)

        connection.execute(
            "INSERT INTO schema_migrations "
            "(migration_id, migration_name, applied_at) "
            "VALUES (?, ?, ?)",
            (MIGRATION_ID, MIGRATION_NAME,
             datetime.now().strftime("%Y-%m-%d"))
        )

        connection.commit()

        # ------------------------------------------
        # Verify
        # ------------------------------------------

        print("")
        for name in TABLES:
            columns = [
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info({})".format(name)
                )
            ]
            rows = connection.execute(
                "SELECT COUNT(*) FROM {}".format(name)
            ).fetchone()[0]
            print("{}: {} columns, {} rows".format(
                name, len(columns), rows))

        device_columns = [
            row[1]
            for row in connection.execute("PRAGMA table_info(devices)")
        ]
        print("")
        print("cost columns:",
              [c for c in device_columns if c in
               ("purchase_price", "purchased_on", "purchase_vendor")])

        # Existing data must be untouched.
        houses = connection.execute(
            "SELECT COUNT(*) FROM houses").fetchone()[0]
        items = connection.execute(
            "SELECT COUNT(*) FROM service_items").fetchone()[0]
        print("houses still:", houses,
              "| service_items still:", items)

        migrations = connection.execute(
            "SELECT migration_id, migration_name "
            "FROM schema_migrations ORDER BY migration_id"
        ).fetchall()
        print("")
        print("migrations:", migrations)

        integrity = connection.execute(
            "PRAGMA integrity_check").fetchone()[0]
        print("integrity:", integrity)

    except Exception as error:
        connection.rollback()
        print("")
        print("FAILED:", type(error).__name__, error)
        print("rolled back - database unchanged")
        return 1

    finally:
        connection.close()

    print("")
    print("OK")
    return 0


def table_exists(connection, name):
    return connection.execute(
        "SELECT COUNT(*) FROM sqlite_master "
        "WHERE type='table' AND name=?", (name,)
    ).fetchone()[0] > 0


if __name__ == "__main__":
    raise SystemExit(main())
