# ==================================================
# Document naming
#
# Builds the on-disk filename for a house document:
#
#   %Address% - %Room% - %Item% - %Why% - %Kind% - %Year% - %Given name%
#
# The name is a copy for humans. The database row is the
# truth: why / kind / year / given name are stored as columns
# and never parsed back out of this string.
#
# Pure functions only. No database, no filesystem, no imports
# from the app, so it can be tested on its own.
# ==================================================

import os
import re
import unicodedata

# Windows forbids these outright; they are stripped from every segment.
ILLEGAL = '\\/:*?"<>|'

PROPERTY = "Property"

ROOM_PRESETS = [
    "Master Bedroom",
    "Bedroom 1",
    "Bedroom 2",
    "Bedroom 3",
    "Bedroom 4",
    "Bedroom 5",
    "Bedroom 6",
    "Kitchen",
    "Living Room",
    "Dining Room",
    "Family Room",
    "Bathroom",
    "Half Bath",
    "Laundry Room",
    "Utility Room",
    "Basement",
    "Attic",
    "Garage",
    "Workbench",
    "Office",
    "Hallway",
    "Entryway",
    "Porch",
    "Deck",
    "Exterior",
]

WHY_PRESETS = ["New", "Repair"]

KIND_PRESETS = [
    "Manual",
    "Receipt",
    "Photo",
    "Warranty",
    "Permit",
    "Inspection",
    "Other",
]

# Names that would collide with the reserved whole-house word.
RESERVED_ROOM_NAMES = [PROPERTY.lower()]


def is_reserved_room_name(name: str) -> bool:
    return (name or "").strip().lower() in RESERVED_ROOM_NAMES


def clean_segment(value: str, fallback: str = "") -> str:
    """Strip characters a filename cannot hold, collapse whitespace."""
    text = unicodedata.normalize("NFC", value or "")
    for ch in ILLEGAL:
        text = text.replace(ch, "")
    # control characters out
    text = "".join(c for c in text if ord(c) >= 32)
    text = re.sub(r"\s+", " ", text).strip()
    # a segment must not be able to look like a separator
    text = text.strip(".-")
    return text or fallback


def build_stem(
    address: str,
    room: str,
    item: str,
    why: str,
    kind: str,
    year: str,
    given_name: str,
) -> str:
    """Return the filename stem (no extension)."""
    # A whole-house document folds room and item into the reserved word,
    # so the two slots never sit empty side by side.
    room = clean_segment(room)
    item = clean_segment(item)
    # A whole-house document has no room. A device that belongs to no
    # room still keeps its own name, so the file says what it is about.
    if is_reserved_room_name(room):
        room = PROPERTY
    if is_reserved_room_name(item):
        room = PROPERTY
        item = ""

    parts = [
        clean_segment(address, "Unknown Address"),
        room or PROPERTY,
        item,
        clean_segment(why),
        clean_segment(kind),
        clean_segment(year),
        clean_segment(given_name),
    ]
    stem = " - ".join(p for p in parts if p)
    return stem[:180].strip(" .-")


def build_filename(
    address: str,
    room: str,
    item: str,
    why: str,
    kind: str,
    year: str,
    given_name: str,
    original_filename: str,
) -> str:
    """Full filename, keeping the original's extension."""
    stem = build_stem(address, room, item, why, kind, year, given_name)
    ext = os.path.splitext(original_filename or "")[1].lower()
    if ext and not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
        ext = ""
    return f"{stem}{ext}"


def unique_filename(folder, filename: str) -> str:
    """Never overwrite. Break collisions with (2), (3), ..."""
    if not os.path.exists(os.path.join(folder, filename)):
        return filename
    stem, ext = os.path.splitext(filename)
    n = 2
    while os.path.exists(os.path.join(folder, f"{stem} ({n}){ext}")):
        n += 1
    return f"{stem} ({n}){ext}"


def guess_year(value: str) -> str:
    """Accept '2024', '2024-06-01', '06/2024' - return '2024' or ''."""
    match = re.search(r"(19|20)\d{2}", value or "")
    return match.group(0) if match else ""
