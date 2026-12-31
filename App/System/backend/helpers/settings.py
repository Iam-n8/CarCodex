"""
MaintainHUB settings bootstrap.

The one thing that lives in a fixed location: a small settings.json
holding where MaintainHUB keeps its customer data (data_root).

Windows:  %LOCALAPPDATA%/MaintainHUB/settings.json
Linux:    ~/.config/maintainhub/settings.json  (XDG_CONFIG_HOME honoured)

This module must not import anything else from the app, so it can be
imported from app_paths.py without any import cycle.
"""

import json
import os
import sys
from pathlib import Path

SETTINGS_VERSION = 1


def settings_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "MaintainHUB"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "maintainhub"


def settings_path() -> Path:
    return settings_dir() / "settings.json"


def settings_exist() -> bool:
    return settings_path().is_file()


def load_settings() -> dict:
    """Read settings.json. Missing file -> {}. Unreadable file -> raise.

    A broken file must never fall back to a default, because that would
    silently point the app at an empty data folder.
    """
    p = settings_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"MaintainHUB settings file is unreadable: {p}\n"
            f"{exc}\n"
            "Fix or delete the file, then restart MaintainHUB."
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"MaintainHUB settings file is not valid: {p}")
    return data


def save_settings(values: dict) -> None:
    """Merge values into settings.json and write it atomically."""
    settings_dir().mkdir(parents=True, exist_ok=True)
    current = load_settings()
    current.update(values)
    current.setdefault("settings_version", SETTINGS_VERSION)
    tmp = settings_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
    tmp.replace(settings_path())
