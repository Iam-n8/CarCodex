"""Read-only look at the MaintainHUB database. Cannot create or change anything."""

import glob
import os
import sqlite3
import sys

import os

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


def open_ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


print("path     :", DB)
print("exists   :", os.path.exists(DB))
if not os.path.exists(DB):
    print("MISSING - do not create it; we need to find the real one.")
    sys.exit()

print("size     :", os.path.getsize(DB), "bytes")
print("modified :", __import__("datetime").datetime.fromtimestamp(os.path.getmtime(DB)))

if os.path.getsize(DB) == 0:
    print("\n*** This file is EMPTY. It is not your database. Stop here. ***")
    sys.exit()

conn = open_ro(DB)
tables = [r[0] for r in conn.execute(
    "select name from sqlite_master where type='table' order by name")]
print("\ntables   :", len(tables))
for t in tables:
    n = conn.execute(f'select count(*) from "{t}"').fetchone()[0]
    print(f"  {t:<32} {n}")

if "schema_migrations" in tables:
    print("\napplied migrations:")
    for row in conn.execute("select migration_id, migration_name from schema_migrations order by migration_id"):
        print("  ", row[0], row[1])
else:
    print("\n*** No schema_migrations table in this file. ***")
    print("    This is not the app's database, or it is a fresh empty one.")

# backups sitting next to it
print("\nbackups next to the database:")
for b in sorted(glob.glob(DB + "*")):
    if b != DB:
        print(f"  {os.path.basename(b):<45} {os.path.getsize(b):>10} bytes")
