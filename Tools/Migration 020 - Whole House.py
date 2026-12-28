# --------------------------------------------------
# Migration 020 - Whole House place
#
# Standalone. No SQLAlchemy, no app imports, no edits to
# the running program. Backs up first, then:
#
#   1. device_service_records.document_id
#      the receipt or invoice attached to a service
#      record. NULL when nothing was attached.
#
#   2. A reserved "Whole House" place in every house
#      plus one device in it, also called "Whole House".
#      House-wide work - pest control, gutter cleaning -
#      needs somewhere to live that is not a room, and
#      a plan and a record need a device to hang from.
#
# Safe to run twice: 020 is skipped if already recorded.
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

MIGRATION_ID = "020"
MIGRATION_NAME = "whole_house_place"

WHOLE_HOUSE = "Whole House"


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

    probe = sqlite3.connect(DB)
    try:
        applied = [str(row[0]) for row in probe.execute(
            "SELECT migration_id FROM schema_migrations")]
    finally:
        probe.close()

    if MIGRATION_ID in applied:
        print("020 already recorded - nothing to do, no backup made")
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = _unique(str(DB) + ".pre020-" + stamp + ".bak")
    shutil.copy2(DB, backup)
    print("backup written:", os.path.basename(backup),
          "({:,} bytes)".format(os.path.getsize(backup)))

    connection = sqlite3.connect(DB)

    try:

        # ------------------------------------------
        # 1. Link a service record to its document
        # ------------------------------------------

        record_columns = columns_of(connection, "device_service_records")

        if "document_id" not in record_columns:
            connection.execute(
                "ALTER TABLE device_service_records "
                "ADD COLUMN document_id INTEGER"
            )
            print("added device_service_records.document_id")

        # ------------------------------------------
        # 2. Whole House place + device, every house
        # ------------------------------------------

        houses = connection.execute(
            "SELECT id FROM houses ORDER BY id").fetchall()

        made_places = 0
        made_devices = 0

        for (house_id,) in houses:
            place = connection.execute(
                "SELECT id FROM places WHERE house_id = ? AND name = ? "
                "AND archived = 0", (house_id, WHOLE_HOUSE)
            ).fetchone()

            if place is None:
                cursor = connection.execute(
                    "INSERT INTO places "
                    "(house_id, parent_id, name, place_type, notes, archived) "
                    "VALUES (?, NULL, ?, ?, NULL, 0)",
                    (house_id, WHOLE_HOUSE, "house")
                )
                place_id = cursor.lastrowid
                made_places += 1
            else:
                place_id = place[0]

            device = connection.execute(
                "SELECT id FROM devices WHERE house_id = ? AND place_id = ? "
                "AND name = ? AND archived = 0",
                (house_id, place_id, WHOLE_HOUSE)
            ).fetchone()

            if device is None:
                connection.execute(
                    "INSERT INTO devices "
                    "(house_id, place_id, name, asset_type, serial, qty, "
                    "manufacturer, model, purchase_vendor, archived) "
                    "VALUES (?, ?, ?, ?, '', 1, '', '', '', 0)",
                    (house_id, place_id, WHOLE_HOUSE, "other")
                )
                made_devices += 1

        print("whole house places added:", made_places)
        print("whole house devices added:", made_devices)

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

        record_columns = columns_of(connection, "device_service_records")
        print("")
        print("device_service_records: {} columns, document_id {}".format(
            len(record_columns),
            "present" if "document_id" in record_columns else "MISSING"))

        rows = connection.execute(
            "SELECT h.name, p.name, d.name FROM places p "
            "JOIN houses h ON h.id = p.house_id "
            "LEFT JOIN devices d ON d.place_id = p.id AND d.name = ? "
            "WHERE p.name = ? AND p.archived = 0 "
            "ORDER BY h.id", (WHOLE_HOUSE, WHOLE_HOUSE)
        ).fetchall()
        print("")
        for name, place, device in rows:
            print("house {} -> place {} -> device {}".format(
                name, place, device))

        migrations = connection.execute(
            "SELECT migration_id FROM schema_migrations "
            "ORDER BY migration_id").fetchall()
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
