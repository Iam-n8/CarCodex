# --------------------------------------------------
# Check Paths - read only, changes nothing.
#
# Run this BEFORE Migration 019. It tells you whether the
# app's own folder helpers can be found, and prints the
# exact folder documents will be saved into.
#
#     python "Check Paths.py"
# --------------------------------------------------

import importlib
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def find_backend(start):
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


def find_db(start):
    d = start
    while True:
        for parts in (("YourDataFolder", "App Data", "Database", "maintainhub.db"),
                      ("App Data", "Database", "maintainhub.db"),
                      ("Database", "maintainhub.db")):
            p = os.path.join(d, *parts)
            if os.path.isfile(p):
                return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def main():
    print("script folder :", HERE)

    backend = find_backend(HERE)
    print("backend       :", backend or "NOT FOUND")
    if backend and backend not in sys.path:
        sys.path.insert(0, backend)

    print()

    # ---- what the new code will use -------------------
    try:
        from helpers import house_documents
        root = house_documents.houses_root()
        print("house root    :", root)
        print("                (via helpers.house_documents)")
    except Exception as exc:
        print("house root    : NOT RESOLVED -", type(exc).__name__, exc)
        root = None

    # ---- what the app exposes, for comparison ---------
    try:
        app_paths = importlib.import_module("helpers.app_paths")
        names = [n for n in dir(app_paths)
                 if n.startswith("get_") and "folder" in n or n.startswith("get_") and "path" in n]
        print("helpers.app_paths:", ", ".join(sorted(names)) or "(no getters)")
    except Exception as exc:
        print("helpers.app_paths: not importable -", type(exc).__name__)

    print()

    db = find_db(HERE)
    if not db:
        print("database      : NOT FOUND")
        return
    print("database      :", db, "({:,} bytes)".format(os.path.getsize(db)))

    conn = sqlite3.connect(db)
    cur = conn.cursor()

    docs = [r[1] for r in cur.execute("PRAGMA table_info(documents)")]
    need = ["house_id", "place_id", "device_id", "why", "kind", "doc_year", "given_name"]
    missing = [c for c in need if c not in docs]
    print("documents     :", "ready" if not missing
          else "MISSING " + ", ".join(missing) + " (run Migration 019)")

    houses = [r[1] for r in cur.execute("PRAGMA table_info(houses)")]
    print("houses.folder_name:", "present" if "folder_name" in houses else "MISSING")
    if "folder_name" in houses:
        for hid, name, folder in cur.execute(
                "SELECT id, name, folder_name FROM houses ORDER BY id"):
            print("   house {}: {!r} -> {!r}".format(hid, name, folder))

    if root:
        print()
        print("house folders under", root + ":")
        if os.path.isdir(root):
            found = False
            for name in sorted(os.listdir(root)):
                full = os.path.join(root, name)
                if os.path.isdir(full):
                    found = True
                    count = len([f for f in os.listdir(full)
                                 if os.path.isfile(os.path.join(full, f))])
                    print("   {}  ({} files)".format(name, count))
            if not found:
                print("   (none yet - created on first upload)")
        else:
            print("   does not exist yet - created on first upload")

    print()
    print("new modules:")
    for module_name in ("helpers.document_naming",
                        "helpers.house_documents",
                        "house.routers.document_house"):
        try:
            importlib.import_module(module_name)
            print("   {}: ok".format(module_name))
        except Exception as exc:
            print("   {}: {}: {}".format(module_name, type(exc).__name__, exc))

    conn.close()

    from models import Document
    print("Document:", [c.name for c in Document.__table__.columns])

    print()
    import house.models.house_model as hm
    print("house_model file:", hm.__file__)
    print("House columns:", [c.name for c in hm.House.__table__.columns])

    from database import SessionLocal
    s = SessionLocal()
    h = s.query(hm.House).filter(hm.House.id == 6).first()
    print("house object:", h.id, repr(getattr(h, "name", None)),
        "folder_name =", repr(getattr(h, "folder_name", "<MISSING ATTR>")))
    s.close()


if __name__ == "__main__":
    main()
