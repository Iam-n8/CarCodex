# --------------------------------------------------
# Fix House Folder Name.py
#
# B6 follow-up. One-off repair for houses created
# after migration 018 (which only backfilled the
# houses that existed on 29 Nov).
#
# Those rows have houses.folder_name = NULL while a
# folder <id>_<address> sits on disk, and
# helpers/house_documents.get_house_folder() refuses
# a house with no folder_name.
#
# This script, for every house with a blank
# folder_name:
#
#   - exactly one <id>_* folder on disk -> store it
#   - none on disk                      -> generate
#                                          <id>_<address>
#                                          (no folder created)
#   - more than one                     -> pick best
#                                          match to the
#                                          current address
#                                          and report it
#
# It never moves or deletes anything. A timestamped
# backup of the database is written first.
# Safe to run twice: blank rows are all that change.
#
# Run from a terminal:  python "Fix House Folder Name.py"
# No drive letters anywhere - paths are found by
# walking up from this script.
# --------------------------------------------------

import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime


def _unique(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base}-{n}{ext}"):
        n += 1
    return f"{base}-{n}{ext}"


def find_app_root(start):
    """Walk up until App/System/backend exists."""
    d = start
    while True:
        if os.path.isdir(os.path.join(d, "App", "System", "backend")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def find_db(start):
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".db"):
        return sys.argv[1]
    app_root = find_app_root(start)
    if app_root:
        for parts in (("YourDataFolder", "App Data", "Database", "maintainhub.db"),
                      ("YourDataFolder", "Database", "maintainhub.db")):
            p = os.path.join(app_root, *parts)
            if os.path.isfile(p):
                return p
    return None


def find_house_root(start):
    app_root = find_app_root(start)
    if app_root:
        for name in ("House", "Houses"):
            p = os.path.join(app_root, "YourDataFolder", name)
            if os.path.isdir(p):
                return p
    return None


DB = find_db(os.path.dirname(os.path.abspath(__file__)))

if not DB:
    print("Could not find maintainhub.db above this script.")
    print("Run it from inside the MaintainHUB folder (terminal, not F5).")
    raise SystemExit(1)

FORBIDDEN_IN_FOLDER = set('\\/:*?"<>|')


def safe_folder(name):
    cleaned = "".join(
        "_" if ch in FORBIDDEN_IN_FOLDER else ch
        for ch in (name or "").strip()
    )
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "Unnamed"


def main():
    print("database:", DB)
    house_root = find_house_root(os.path.dirname(os.path.abspath(__file__)))
    print("house folder root:", house_root if house_root else "NOT FOUND")
    print("")

    connection = sqlite3.connect(DB)
    try:
        columns = [r[1] for r in connection.execute("PRAGMA table_info(houses)")]
        if "folder_name" not in columns:
            print("houses.folder_name does not exist - run Migration 018 first.")
            return 1

        rows = connection.execute(
            "SELECT id, name, address, folder_name FROM houses ORDER BY id"
        ).fetchall()

        blanks = [r for r in rows if not (r[3] or "").strip()]

        print("houses: {}   blank folder_name: {}".format(len(rows), len(blanks)))
        print("")

        if not blanks:
            print("Nothing to fix - every house has a folder name.")
            return 0

        on_disk = {}
        if house_root and os.path.isdir(house_root):
            for entry in sorted(os.listdir(house_root)):
                full = os.path.join(house_root, entry)
                if not os.path.isdir(full):
                    continue
                match = re.match(r"^(\d+)_", entry)
                if match:
                    on_disk.setdefault(int(match.group(1)), []).append(entry)

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = _unique(str(DB) + ".pre-folderfix-" + stamp + ".bak")
        shutil.copy2(DB, backup)
        print("backup written:", os.path.basename(backup))
        print("")

        changed = 0
        for house_id, name, address, _old in blanks:
            candidates = list(on_disk.get(house_id, []))

            if len(candidates) == 1:
                value = candidates[0]
                source = "from disk"
            elif len(candidates) > 1:
                want = safe_folder(address or name or "").lower()
                prefix = "{}_".format(house_id)

                def score(entry):
                    tail = entry[len(prefix):].lower()
                    if tail == want:
                        return 2
                    if want and (want in tail or tail in want):
                        return 1
                    return 0

                ranked = sorted(
                    candidates,
                    key=lambda e: (score(e),
                                   os.path.getmtime(os.path.join(house_root, e))),
                    reverse=True,
                )
                value = ranked[0]
                source = "from disk (AMBIGUOUS - picked best match; others: {})".format(
                    ", ".join(e for e in candidates if e != value)
                )
            else:
                value = "{}_{}".format(house_id, safe_folder(address or name or ""))
                source = "generated (no folder on disk yet)"

            connection.execute(
                "UPDATE houses SET folder_name = ? WHERE id = ?",
                (value, house_id),
            )
            changed += 1
            print("  {:<4} {:<36} {}".format(house_id, value, source))

        connection.commit()

        print("")
        for house_id, name, address, folder_name in connection.execute(
            "SELECT id, name, address, folder_name FROM houses ORDER BY id"
        ):
            print("  {:<4} {:<30} {}".format(house_id, (name or "")[:30], folder_name))

        remaining = connection.execute(
            "SELECT COUNT(*) FROM houses "
            "WHERE folder_name IS NULL OR TRIM(folder_name) = ''"
        ).fetchone()[0]
        print("")
        print("changed: {}".format(changed))
        print("blank folder_name remaining: {}".format(remaining))
        print("integrity:", connection.execute("PRAGMA integrity_check").fetchone()[0])
        print("")
        print("OK")
        return 0
    except Exception as error:
        connection.rollback()
        print("")
        print("FAILED:", type(error).__name__, error)
        print("rolled back - database unchanged")
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
