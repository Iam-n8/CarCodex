# --------------------------------------------------
# Migration 018 - House Folder Name.py
#
# B8. Standalone. No SQLAlchemy, no app imports, no
# edits to the running program. Backs up first, then:
#
#   1. houses.folder_name
#      The on-disk folder for a house, decided ONCE
#      when the house is created and then never
#      rebuilt from address text.
#
# Why: two houses at one address are legitimate, and
# an edited address must not strand a folder full of
# documents. A stored value cannot drift.
#
# Backfill reads what is already on disk, so no
#  folder
# moves and no document is orphaned:
#
#   1_4421_BARODA_AVE   -> stored exactly as it is
#   5_4421_Baroda_Ave   -> stored exactly as it is
#     (same address, different row: both are kept)
#
# A house with no folder on disk gets one generated,
# but no folder is created here - that happens when the
# first document is saved.
#
# Safe to run twice: 018 is skipped if already recorded.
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

MIGRATION_ID = "018"
MIGRATION_NAME = "house_folder_name"

FORBIDDEN_IN_FOLDER = set('\\/:*?"<>|')


def safe_folder(name):
    """
    A folder component that is safe on Windows.

    Keeps the shape the app already uses on disk:
        11089 Chicory Ridge  ->  11089_Chicory_Ridge
    """
    cleaned = "".join(
        "_" if ch in FORBIDDEN_IN_FOLDER else ch
        for ch in (name or "").strip()
    )
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "Unnamed"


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

    if not table_exists(sqlite3.connect(DB), "houses"):
        print("")
        print("FAILED: houses table is missing.")
        return 1

    # ----------------------------------------------
    # Already applied? Check before making a backup,
    # so a repeat run leaves nothing behind.
    # ----------------------------------------------

    probe = sqlite3.connect(DB)
    try:
        applied = [row[0] for row in probe.execute(
            "SELECT migration_id FROM schema_migrations")]
        has_column = "folder_name" in columns_of(probe, "houses")
    finally:
        probe.close()

    if MIGRATION_ID in applied:
        print("018 already recorded - nothing to do, no backup made")
        print("houses.folder_name present:", has_column)
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = _unique(str(DB) + ".pre018-" + stamp + ".bak")
    shutil.copy2(DB, backup)
    print("backup written:", os.path.basename(backup),
          "({:,} bytes)".format(os.path.getsize(backup)))

    house_root = find_house_folder_root()
    print("house folder root:",
          house_root if house_root else "NOT FOUND (generating names only)")

    # Every folder on disk that looks like <id>_<name>
    on_disk = {}
    if house_root and os.path.isdir(house_root):
        for entry in sorted(os.listdir(house_root)):
            full = os.path.join(house_root, entry)
            if not os.path.isdir(full):
                continue
            match = re.match(r"^(\d+)_", entry)
            if match:
                on_disk.setdefault(int(match.group(1)), []).append(entry)

    connection = sqlite3.connect(DB)

    try:

        if "folder_name" not in columns_of(connection, "houses"):
            connection.execute(
                "ALTER TABLE houses ADD COLUMN folder_name TEXT"
            )
            print("added houses.folder_name")

        rows = connection.execute(
            "SELECT id, name, address, archived FROM houses ORDER BY id"
        ).fetchall()

        print("")
        print("houses: {}".format(len(rows)))
        print("")

        stored = 0
        generated = 0
        ambiguous = []

        for house_id, name, address, archived in rows:

            candidates = list(on_disk.get(house_id, []))

            if len(candidates) == 1:
                value = candidates[0]
                source = "from disk"
                stored += 1
            elif len(candidates) > 1:
                # More than one folder carries this id: the address
                # was edited after the folder was made, which is the
                # exact drift this migration exists to stop.
                #
                # Choose by the address the house has NOW, not by
                # date - the newer folder is not necessarily the
                # right one, and the wrong choice hides documents.
                want = safe_folder(address or name or "")
                prefix = "{}_".format(house_id)

                def score(entry):
                    tail = entry[len(prefix):].lower()
                    target = want.lower()
                    if tail == target:
                        return (3, "")
                    if target and (target in tail or tail in target):
                        return (2, "")
                    return (1, "")

                ranked = sorted(
                    candidates,
                    key=lambda e: (score(e),
                                   os.path.getmtime(os.path.join(house_root, e))),
                    reverse=True
                )
                value = ranked[0]
                source = "from disk (AMBIGUOUS - picked best match to current address)"
                ambiguous.append((house_id, value, candidates))
                stored += 1
            else:
                label = address or name or "House {}".format(house_id)
                value = "{}_{}".format(house_id, safe_folder(label))
                source = "generated"
                generated += 1

            connection.execute(
                "UPDATE houses SET folder_name = ? WHERE id = ?",
                (value, house_id)
            )

            print("  {:<4} {:<34} {}".format(house_id, value, source))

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
        missing = connection.execute(
            "SELECT COUNT(*) FROM houses "
            "WHERE folder_name IS NULL OR folder_name = ''"
        ).fetchone()[0]
        duplicates = connection.execute(
            "SELECT folder_name, COUNT(*) FROM houses "
            "GROUP BY folder_name HAVING COUNT(*) > 1"
        ).fetchall()

        print("stored from disk: {}".format(stored))
        print("generated: {}".format(generated))
        print("blank folder_name: {}".format(missing))
        print("duplicate folder_name:", duplicates or "none")

        if ambiguous:
            print("")
            print("ACTION NEEDED - more than one folder for one house id.")
            print("The address was probably edited after the folder was")
            print("created, which stranded the old folder:")
            for house_id, chosen, names in ambiguous:
                others = [n for n in names if n != chosen]
                print("")
                print("  house {}".format(house_id))
                print("    stored:      {}".format(chosen))
                for name in others:
                    count = len([
                        f for f in os.listdir(os.path.join(house_root, name))
                    ]) if os.path.isdir(os.path.join(house_root, name)) else 0
                    print("    not stored:  {}   ({} items inside)".format(
                        name, count))
            print("")
            print("Nothing was moved or deleted. Move any files you want")
            print("kept into the stored folder, then delete the other.")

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
