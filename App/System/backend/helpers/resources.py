"""
Bundled resource paths (templates, static, SVG, png).

Dev:     the repo's App/System/backend folder.
Frozen:  the bundle folder (PyInstaller _MEIPASS or the exe's folder).

Only for files shipped with the program. Customer data goes through
app_paths.get_data_root().
"""

import sys
from pathlib import Path


def res(*parts) -> Path:
    """Path to a bundled resource, e.g. res("vehicle", "templates", "SVG")."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    else:
        base = Path(__file__).resolve().parents[1]   # App/System/backend
    return base.joinpath(*parts)
