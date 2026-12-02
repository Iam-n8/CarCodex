# --------------------------------------------------
# Migration 017 - Maintenance Schedule.py
#
# Standalone. No SQLAlchemy, no app imports, no edits to
# the running program. Backs up first, then:
#
#   1. device_service_records.service_item_id
#      which catalog task a completed repair was.
#      NULL for ad-hoc work.
#
#   2. device_maintenance_plans
#      "this device repeats this catalog task every N
#      months". Last performed is stored; the next due
#      date is CALCULATED, never stored.
#
# Safe to run twice: 017 is skipped if already recorded.
# --------------------------------------------------

import os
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

    Order:
      1. A path given on the command line.
      2. The app's own resolver, helpers/app_paths.py, if we can
         import it (no app config needed - we only call a getter).
      3. Walk up from this script looking for the known layouts.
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


DB = find_db()

if not DB:
    print("Could not find maintainhub.db in this folder or any parent.")
    print("Pass the path as an argument if it lives elsewhere.")
    raise SystemExit(1)

MIGRATION_ID = "017"
MIGRATION_NAME = "device_maintenance_schedule"

PLANS_TABLE = """
    CREATE TABLE IF NOT EXISTS device_maintenance_plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id INTEGER NOT NULL,
        service_item_id INTEGER NOT NULL,
        interval_months INTEGER NOT NULL,
        last_performed_on TEXT,
        notes TEXT,
        archived INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY (device_id) REFERENCES devices (id),
        FOREIGN KEY (service_item_id) REFERENCES service_items (id)
    )
"""

INDEXES = [
    """CREATE UNIQUE INDEX IF NOT EXISTS idx_plans_device_item
       ON device_maintenance_plans (device_id, service_item_id)
       WHERE archived = 0""",
    """CREATE INDEX IF NOT EXISTS idx_plans_device
       ON device_maintenance_plans (device_id)""",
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

    if not table_exists(sqlite3.connect(DB), "device_service_records"):
        print("")
        print("FAILED: device_service_records is missing.")
        print("Migration 016 must run first.")
        return 1

    # ----------------------------------------------
    # Already applied? Check before making a backup,
    # so a repeat run leaves nothing behind.
    # ----------------------------------------------

    probe = sqlite3.connect(DB)
    try:
        applied = [row[0] for row in probe.execute(
            "SELECT migration_id FROM schema_migrations")]
        plans_present = table_exists(probe, "device_maintenance_plans")
    finally:
        probe.close()

    if MIGRATION_ID in applied:
        print("017 already recorded - nothing to do, no backup made")
        print("plans table present:", plans_present)
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = _unique(str(DB) + ".pre017-" + stamp + ".bak")
    shutil.copy2(DB, backup)
    print("backup written:", os.path.basename(backup),
          "({:,} bytes)".format(os.path.getsize(backup)))

    connection = sqlite3.connect(DB)

    try:

        # ------------------------------------------
        # 1. Link a service record to a catalog task
        # ------------------------------------------

        record_columns = columns_of(connection, "device_service_records")

        if "service_item_id" not in record_columns:
            connection.execute(
                "ALTER TABLE device_service_records "
                "ADD COLUMN service_item_id INTEGER"
            )
            print("added device_service_records.service_item_id")

        # ------------------------------------------
        # 2. The schedule itself
        # ------------------------------------------

        connection.execute(PLANS_TABLE)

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
        plan_columns = columns_of(connection, "device_maintenance_plans")
        print("device_maintenance_plans: {} columns".format(
            len(plan_columns)))
        print("  ", plan_columns)

        record_columns = columns_of(connection, "device_service_records")
        print("")
        print("service records: {} columns, service_item_id {}"
              .format(len(record_columns),
                      "present" if "service_item_id" in record_columns
                      else "MISSING"))

        # No next_due_on anywhere: it is calculated.
        leaks = [c for c in plan_columns if "next" in c.lower()]
        print("stored next-due columns:", leaks or "none (calculated)")

        print("")
        locations = connection.execute(
            "SELECT COUNT(*) FROM places").fetchone()[0]
        devices = connection.execute(
            "SELECT COUNT(*) FROM devices").fetchone()[0]
        records = connection.execute(
            "SELECT COUNT(*) FROM device_service_records").fetchone()[0]
        houses = connection.execute(
            "SELECT COUNT(*) FROM houses").fetchone()[0]
        items = connection.execute(
            "SELECT COUNT(*) FROM service_items").fetchone()[0]
        print("places {} | devices {} | records {} "
              "| houses {} | service_items {}".format(
                  locations, devices, records, houses, items))

        migrations = connection.execute(
            "SELECT migration_id, migration_name "
            "FROM schema_migrations ORDER BY migration_id"
        ).fetchall()
        print("")
        print("migrations:", [m[0] for m in migrations])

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


if __name__ == "__main__":
    raise SystemExit(main())
