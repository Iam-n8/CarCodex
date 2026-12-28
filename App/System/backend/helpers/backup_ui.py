# --------------------------------------------------
# backup_ui.py
#
# Maintain Hub Settings -> Backup (B11b)
#
# Purpose:
# - GET /settings/backup/download  streams a zip of
#   the whole YourDataFolder to the browser, which
#   places it in the user's Downloads folder
#
# Notes:
# - The zip is built in a temp folder outside the
#   data folder, sent, then deleted
# - No path field and no folder dialog: the browser
#   chooses the destination (Downloads)
# - Restore is instructions only (see settings.html)
# --------------------------------------------------

import shutil

from fastapi import APIRouter
from fastapi.responses import FileResponse

from starlette.background import BackgroundTask

from helpers.backup_service import create_full_backup


router = APIRouter()


def _cleanup(temp_folder):

    shutil.rmtree(temp_folder, ignore_errors=True)


@router.get(
    "/settings/backup/download",
    name="backup_full_download"
)
def download_full_backup():

    zip_path, temp_folder, filename, size = create_full_backup()

    print(
        "Full backup: {} ({} MB)".format(
            filename,
            round(size / (1024 * 1024), 1)
        )
    )

    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(_cleanup, temp_folder)
    )
