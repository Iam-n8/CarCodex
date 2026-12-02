"""
Fix the NULL migration_id left on row 015 by the catalog loader.

- makes a timestamped backup first
- only touches the row with migration_id IS NULL
- safe to run twice
"""
import sqlite3, shutil, os, datetime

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

if not os.path.exists(DB):
    raise SystemExit(f"Database not found:\n  {DB}")

stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
bak = _unique(f"{DB}.pre-fix015-{stamp}.bak")
shutil.copy2(DB, bak)
print(f"backup written: {os.path.basename(bak)}  ({os.path.getsize(bak):,} bytes)")

con = sqlite3.connect(DB)
print("\nbefore:")
for r in con.execute("SELECT rowid, * FROM schema_migrations ORDER BY rowid"):
    print("  ", r)

cur = con.execute(
    "UPDATE schema_migrations SET migration_id = '015', "
    "migration_name = 'load_service_catalog' WHERE migration_id IS NULL"
)
con.commit()
print(f"\nrows updated: {cur.rowcount}")

print("\nafter:")
for r in con.execute("SELECT rowid, * FROM schema_migrations ORDER BY rowid"):
    print("  ", r)

n_null = con.execute(
    "SELECT COUNT(*) FROM schema_migrations WHERE migration_id IS NULL"
).fetchone()[0]
n_rows = con.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
ok = con.execute("PRAGMA integrity_check").fetchone()[0]
con.close()

print(f"\nrows: {n_rows}   null ids: {n_null}   integrity: {ok}")
print("OK" if n_null == 0 and ok == "ok" else "PROBLEM - stop and send me this output")
