# --------------------------------------------------
# Migration 021 - visit_id + starter vendors
#
# Standalone. No SQLAlchemy, no app imports, no edits to
# the running program. Backs up first, then:
#
#   1. device_service_records.visit_id
#      Every record written by one maintenance visit
#      shares a visit id, so the visit can be edited or
#      deleted as a unit (Update 23).
#
#   2. Backfill: existing records that have no visit id
#      are grouped by house + device + date + vendor +
#      invoice + document and given one id per group.
#      So visits logged before this update are editable
#      too.
#

#   3. Two starter vendors, if they do not exist yet:
#        Homeowner  (House,   preferred)
#        My Garage  (Vehicle, preferred)
#
# Safe to run twice: 021 is skipped if already recorded.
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

MIGRATION_ID = "021"
MIGRATION_NAME = "visit_id_and_starter_vendors"

STARTER_VENDORS = [
    ("Homeowner", "House"),
    ("My Garage", "Vehicle"),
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
        if not table_exists(probe, "device_service_records"):
            print("")
            print("FAILED: device_service_records is missing.")
            print("Migration 016 must run first.")
            return 1

        applied = [str(row[0]) for row in probe.execute(
            "SELECT migration_id FROM schema_migrations")]
    finally:
        probe.close()

    if MIGRATION_ID in applied:
        print("021 already recorded - nothing to do, no backup made")
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = _unique(str(DB) + ".pre021-" + stamp + ".bak")
    shutil.copy2(DB, backup)
    print("backup written:", os.path.basename(backup),
          "({:,} bytes)".format(os.path.getsize(backup)))

    connection = sqlite3.connect(DB)

    try:

        # ------------------------------------------
        # 1. visit_id column
        # ------------------------------------------

        record_columns = columns_of(connection, "device_service_records")

        if "visit_id" not in record_columns:
            connection.execute(
                "ALTER TABLE device_service_records "
                "ADD COLUMN visit_id INTEGER"
            )
            print("added device_service_records.visit_id")

        # ------------------------------------------
        # 2. Backfill: one visit id per group
        # ------------------------------------------

        highest = connection.execute(
            "SELECT COALESCE(MAX(visit_id), 0) FROM device_service_records"
        ).fetchone()[0]
        next_id = int(highest) + 1

        groups = connection.execute(
            "SELECT house_id, device_id, performed_on, "
            "COALESCE(vendor, ''), COALESCE(invoice_number, ''), "
            "COALESCE(document_id, -1), COUNT(*) "
            "FROM device_service_records "
            "WHERE visit_id IS NULL "
            "GROUP BY house_id, device_id, performed_on, "
            "COALESCE(vendor, ''), COALESCE(invoice_number, ''), "
            "COALESCE(document_id, -1) "
            "ORDER BY MIN(id)"
        ).fetchall()

        filled = 0
        made = 0

        for (house_id, device_id, performed_on, vendor,
             invoice_number, doc_key, count) in groups:

            connection.execute(
                "UPDATE device_service_records SET visit_id = ? "
                "WHERE visit_id IS NULL AND house_id = ? AND device_id = ? "
                "AND performed_on = ? "
                "AND COALESCE(vendor, '') = ? "
                "AND COALESCE(invoice_number, '') = ? "
                "AND COALESCE(document_id, -1) = ?",
                (next_id, house_id, device_id, performed_on,
                 vendor, invoice_number, doc_key)
            )
            filled += count
            made += 1
            next_id += 1

        print("visit ids backfilled:", filled, "records in", made, "visits")

        # ------------------------------------------
        # 3. Starter vendors
        # ------------------------------------------

        vendor_columns = []
        if table_exists(connection, "vendors"):
            vendor_columns = columns_of(connection, "vendors")

        added = []
        if vendor_columns:
            for name, domain in STARTER_VENDORS:
                exists = connection.execute(
                    "SELECT id FROM vendors WHERE name = ? "
                    "AND COALESCE(archived, 0) = 0", (name,)
                ).fetchone()
                if exists is not None:
                    continue
                connection.execute(
                    "INSERT INTO vendors "
                    "(name, vendor_type, domain, is_preferred, archived) "
                    "VALUES (?, NULL, ?, 1, 0)",
                    (name, domain)
                )
                added.append("{} ({})".format(name, domain))
        print("starter vendors added:", ", ".join(added) if added else "none (already present)")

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
        print("device_service_records: {} columns, visit_id {}".format(
            len(record_columns),
            "present" if "visit_id" in record_columns else "MISSING"))

        visits = connection.execute(
            "SELECT COUNT(DISTINCT visit_id), "
            "SUM(CASE WHEN visit_id IS NULL THEN 1 ELSE 0 END) "
            "FROM device_service_records"
        ).fetchone()
        print("visits:", visits[0], "records without a visit:", visits[1])

        vendors = connection.execute(
            "SELECT name, domain, is_preferred FROM vendors "
            "WHERE name IN ('Homeowner', 'My Garage')"
        ).fetchall()
        print("")
        for name, domain, pref in vendors:
            print("vendor {} -> domain {} -> preferred {}".format(
                name, domain, pref))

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
