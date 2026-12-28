# --------------------------------------------------
# db_backup.py
#
# Maintain Hub database backup (B11a)
#
# Purpose:
# - Take one timestamped copy of maintainhub.db on
#   startup, before any migration touches it
# - Keep the newest 5 copies
# - Do nothing when the database has not changed
#
# Notes:
# - Plain .db files in YourDataFolder/App Data/Backups
# - Restore = stop the app, copy one back over
#   maintainhub.db
# - The copy is made with SQLite's backup API, not a
#   file copy, so it is consistent while the app runs
# - Writes nothing inside App/
# --------------------------------------------------

import json
import sqlite3

from datetime import datetime

from helpers.app_paths import (
    get_database_path,
    get_backups_folder
)


# --------------------------------------------------
# Settings
# --------------------------------------------------

KEEP = 5

PREFIX = "maintainhub_"

STATE_FILE = "_db_backup_state.json"


# --------------------------------------------------
# Helpers
# --------------------------------------------------

def _fingerprint(database_path):

    stat = database_path.stat()

    return {
        "size": stat.st_size,
        "mtime": int(stat.st_mtime)
    }


def _read_state(folder):

    state_path = folder / STATE_FILE

    if not state_path.exists():
        return {}

    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(folder, state):

    state_path = folder / STATE_FILE

    state_path.write_text(
        json.dumps(state, indent=2),
        encoding="utf-8"
    )


def _existing_backups(folder):

    backups = []

    for path in folder.glob(PREFIX + "*.db"):

        if not path.is_file():
            continue

        try:
            backups.append((path.stat().st_mtime, path.name, path))
        except OSError:
            continue

    backups.sort()

    return [entry[2] for entry in backups]


def _next_name(folder, moment):

    base = "{}{}".format(
        PREFIX,
        moment.strftime("%Y-%m-%d_%H%M")
    )

    candidate = folder / (base + ".db")

    counter = 2

    while candidate.exists():

        candidate = folder / "{}_{}.db".format(base, counter)

        counter += 1

    return candidate


def _copy_database(database_path, target):

    """
    Consistent copy through SQLite's backup API.
    Writes to target.partial first, then renames.
    """

    partial = target.with_suffix(".partial")

    if partial.exists():
        partial.unlink()

    source = sqlite3.connect(str(database_path))

    try:
        destination = sqlite3.connect(str(partial))

        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()

    # quick check: the copy must open and be sound
    check = sqlite3.connect(str(partial))

    try:
        result = check.execute("PRAGMA quick_check").fetchone()
    finally:
        check.close()

    if not result or result[0] != "ok":
        partial.unlink()
        raise RuntimeError(
            "backup copy failed quick_check: {}".format(result)
        )

    # rename over target (Windows-safe: target does not exist)
    partial.replace(target)


def _rotate(folder):

    backups = _existing_backups(folder)

    removed = []

    while len(backups) > KEEP:

        oldest = backups.pop(0)

        try:
            oldest.unlink()
            removed.append(oldest.name)
        except OSError:
            pass

    return removed


# --------------------------------------------------
# Entry Point
# --------------------------------------------------

def backup_database_on_startup(verbose=True):

    """
    Copy maintainhub.db into App Data/Backups when it
    has changed since the last copy. Returns the name
    of the new backup, or None when nothing was done.
    """

    database_path = get_database_path()

    if not database_path.exists():
        return None

    folder = get_backups_folder()

    folder.mkdir(
        parents=True,
        exist_ok=True
    )

    fingerprint = _fingerprint(database_path)

    state = _read_state(folder)

    previous = state.get("fingerprint") or {}

    # skip when nothing changed and the last copy is still there
    last_name = state.get("last_backup")

    if (
        previous.get("size") == fingerprint["size"]
        and previous.get("mtime") == fingerprint["mtime"]
        and last_name
        and (folder / last_name).exists()
    ):
        return None

    moment = datetime.now()

    target = _next_name(folder, moment)

    _copy_database(database_path, target)

    removed = _rotate(folder)

    _write_state(
        folder,
        {
            "fingerprint": fingerprint,
            "last_backup": target.name,
            "taken_at": moment.isoformat(timespec="seconds")
        }
    )

    if verbose:
        print(
            "Database backup: {} (kept {}, removed {})".format(
                target.name,
                len(_existing_backups(folder)),
                len(removed)
            )
        )

    return target.name


if __name__ == "__main__":

    name = backup_database_on_startup()

    if name is None:
        print("Database unchanged since last backup - nothing to do.")
