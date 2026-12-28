# --------------------------------------------------
# backup_service.py
#
# Maintain Hub full folder backup (B11b)
#
# Purpose:
# - Zip the whole YourDataFolder for a download
# - The database goes in through SQLite's
#   backup API, not a raw copy of a live file
# - App Data/Backups (the 5 start-up DB copies)
#   is left out of the zip
# - The zip is built in a temp folder outside
#   YourDataFolder and served as a download, so
#   the user's Downloads folder receives it
#
# Notes:
# - Writes nothing inside App/ and nothing inside
#   YourDataFolder
# - No drive letters: paths come from app_paths
# --------------------------------------------------

import json
import shutil
import sqlite3
import tempfile
import zipfile

from datetime import datetime
from pathlib import Path

from helpers.app_paths import (
    get_database_path,
    get_backups_folder
)

# --------------------------------------------------
# Settings
# --------------------------------------------------

EXCLUDED_FOLDERS = (
    "App Data/Backups",
    "App Data/Temp",
    "__pycache__",
)

EXCLUDED_NAMES = (
    "Thumbs.db",
    "desktop.ini",
)

APP_VERSION_FALLBACK = "unknown"


# --------------------------------------------------
# Helpers
# --------------------------------------------------

def get_data_folder():

    """
    YourDataFolder = two levels above the database:

      YourDataFolder/App Data/Database/maintainhub.db
    """

    return get_database_path().parents[2]


def _is_excluded(relative_path):

    as_posix = relative_path.as_posix()

    for folder in EXCLUDED_FOLDERS:
        if as_posix == folder or as_posix.startswith(folder + "/"):
            return True

    return relative_path.name in EXCLUDED_NAMES


def _copy_database(database_path, target):

    source = sqlite3.connect(str(database_path))

    try:
        destination = sqlite3.connect(str(target))

        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def _manifest(data_folder, database_path):

    counts = {}

    try:
        connection = sqlite3.connect(str(database_path))

        try:
            names = [
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            ]

            for table in ("houses", "places", "devices", "documents"):

                if table in names:
                    counts[table] = connection.execute(
                        "SELECT COUNT(*) FROM {}".format(table)
                    ).fetchone()[0]
        finally:
            connection.close()
    except Exception:
        pass

    return {
        "created": datetime.now().isoformat(timespec="seconds"),
        "app": "MaintainHUB",
        "app_version": APP_VERSION_FALLBACK,
        "schema_version": None,
        "counts": counts,
        "note": "Full backup of YourDataFolder. Database copied with SQLite backup API. App Data/Backups not included."
    }


# --------------------------------------------------
# Entry Point
# --------------------------------------------------

def create_full_backup():

    """
    Build the zip in a fresh temp folder.

    Returns (zip_path, temp_folder, filename, bytes_written).
    The caller must delete temp_folder when it is done
    with the file (the route does this in a background
    task after the download finishes).
    """

    data_folder = get_data_folder()

    if not data_folder.is_dir():
        raise RuntimeError(
            "Data folder not found: {}".format(data_folder)
        )

    database_path = get_database_path()

    moment = datetime.now()

    filename = "MaintainHUB_YourDataFolder_{}.zip".format(
        moment.strftime("%Y-%m-%d_%H%M")
    )

    temp_folder = Path(tempfile.mkdtemp(prefix="maintainhub-backup-"))

    zip_path = temp_folder / filename

    partial = temp_folder / (filename + ".partial")

    db_relative = database_path.relative_to(data_folder)

    db_temp = temp_folder / "maintainhub.db"

    if database_path.exists():
        _copy_database(database_path, db_temp)

    with zipfile.ZipFile(
        partial,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6
    ) as archive:

        for path in sorted(data_folder.rglob("*")):

            if not path.is_file():
                continue

            relative = path.relative_to(data_folder)

            if _is_excluded(relative):
                continue

            if relative == db_relative:
                # added below from the consistent copy
                continue

            archive.write(path, relative.as_posix())

        if db_temp.exists():
            archive.write(db_temp, db_relative.as_posix())

        manifest = _manifest(data_folder, database_path)

        archive.writestr(
            "maintainhub-backup-manifest.json",
            json.dumps(manifest, indent=2)
        )

    partial.replace(zip_path)

    if db_temp.exists():
        db_temp.unlink()

    size = zip_path.stat().st_size

    return zip_path, temp_folder, filename, size
