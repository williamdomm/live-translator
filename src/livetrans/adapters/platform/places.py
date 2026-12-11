"""Where a file chooser can jump to: home, the videos folder, then every drive or volume."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def videos_folder() -> Path:
    """The user's videos folder (Movies on macOS, Videos on Windows), else the home folder."""
    home = Path.home()
    return next((d for d in (home / "Movies", home / "Videos") if d.is_dir()), home)


def drives() -> list[Path]:
    """Mounted drives without touching them, so an empty card reader does not stall the UI."""
    if sys.platform == "win32":
        return [Path(d) for d in os.listdrives()]
    volumes = Path("/Volumes")
    return [Path("/")] + (sorted(volumes.iterdir()) if volumes.is_dir() else [])
