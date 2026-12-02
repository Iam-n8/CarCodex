# ==================================================
# House documents
#
# Sits beside helpers/storage.py and deliberately does not
# modify it, so vehicle uploads are untouched.
#
# One flat folder per house:
#     YourDataFolder\House\<houses.folder_name>\
#
# The folder name is read from the house row (B8) and never
# rebuilt from address text, so editing an address never
# strands documents.
# ==================================================

import hashlib
import os
import shutil
from datetime import datetime

from helpers.document_naming import build_filename, unique_filename

FOLDER_CACHE = {}


def _import_attr(*candidates):
    """Find the app's own 'where is the data folder' helper.

    The app already knows this; we ask rather than hard-code a
    path. Nothing is ever attached to a drive letter.
    """
    import importlib

    for module_name, attr in candidates:
        try:
            module = importlib.import_module(module_name)
        except Exception:
            continue
        fn = getattr(module, attr, None)
        if callable(fn):
            return fn
    return None


def get_customer_data_folder() -> str:
    fn = _import_attr(
        ("helpers.app_paths", "get_customer_data_folder"),
        ("helpers.filesystem", "get_customer_data_folder"),
        ("helpers.storage", "get_customer_data_folder"),
        ("helpers.paths", "get_customer_data_folder"),
        ("helpers.filesystem", "get_data_folder"),
        ("helpers.storage", "get_data_folder"),
    )
    if fn is None:
        raise RuntimeError(
            "Could not find the app's data folder helper. Expected one of "
            "get_customer_data_folder() / get_data_folder() in helpers.app_paths, "
            "helpers.filesystem, helpers.storage or helpers.paths. "
            "Run 'Check Paths.py' and send the output."
        )
    return fn()


def houses_root() -> str:
    root = os.path.join(get_customer_data_folder(), "House")
    os.makedirs(root, exist_ok=True)
    return root


def get_house_folder(house) -> str:
    """Folder for one house, created on demand. Never derived from address."""
    folder_name = (getattr(house, "folder_name", None) or "").strip()
    if not folder_name:
        # Should not happen after migration 018, but never guess:
        # guessing is exactly the bug B8 removed.
        raise RuntimeError(
            f"House {getattr(house, 'id', '?')} has no folder_name. "
            "Run Migration 018 first."
        )
    folder = os.path.join(houses_root(), folder_name)
    os.makedirs(folder, exist_ok=True)
    return folder


def address_label(house) -> str:
    """Street address for the filename. Falls back to the house name."""
    address = (getattr(house, "address", None) or "").strip()
    return address or (getattr(house, "name", None) or "").strip() or "Unknown Address"


def save_house_document_file(
    house,
    original_filename: str,
    content: bytes,
    room: str = "",
    item: str = "",
    why: str = "",
    kind: str = "",
    year: str = "",
    given_name: str = "",
):
    """Write the file into the house folder.

    Returns (file_name, file_path) where file_path is relative to the
    customer data folder, so moving the data folder does not break rows.
    """
    folder = get_house_folder(house)
    filename = build_filename(
        address=address_label(house),
        room=room,
        item=item,
        why=why,
        kind=kind,
        year=year,
        given_name=given_name,
        original_filename=original_filename,
    )
    filename = unique_filename(folder, filename)

    full_path = os.path.join(folder, filename)
    with open(full_path, "wb") as handle:
        handle.write(content)

    rel_path = os.path.relpath(full_path, get_customer_data_folder())
    return filename, rel_path.replace("\\", "/")


def resolve_house_document_path(file_path: str) -> str:
    """Turn a stored relative path back into an absolute one."""
    if not file_path:
        raise RuntimeError("Document has no file_path")
    if os.path.isabs(file_path):
        return file_path
    return os.path.join(get_customer_data_folder(), file_path.replace("/", os.sep))


def delete_house_document_file(file_path: str) -> bool:
    try:
        full = resolve_house_document_path(file_path)
    except Exception:
        return False
    if os.path.exists(full):
        os.remove(full)
        return True
    return False


def archive_house_document_file(file_path: str) -> str:
    """Move a file to an Archive subfolder rather than deleting it."""
    full = resolve_house_document_path(file_path)
    if not os.path.exists(full):
        return file_path
    archive_dir = os.path.join(os.path.dirname(full), "Archive")
    os.makedirs(archive_dir, exist_ok=True)
    target = os.path.join(archive_dir, os.path.basename(full))
    if os.path.exists(target):
        stem, ext = os.path.splitext(os.path.basename(full))
        target = os.path.join(
            archive_dir, f"{stem} ({datetime.now():%Y%m%d%H%M%S}){ext}"
        )
    shutil.move(full, target)
    rel = os.path.relpath(target, get_customer_data_folder())
    return rel.replace("\\", "/")
