"""Where the app runs from: a source checkout / installed package, or a packaged build (PyInstaller).

A packaged build has no `python -m livetrans`: the executable itself is the entry point, and tools that ship
with it (llama.cpp's `llama-server`) sit in a folder next to it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BUNDLED_TOOLS_DIR = "tools"


def is_packaged() -> bool:
    return bool(getattr(sys, "frozen", False))


def self_command() -> list[str]:
    """The command that starts this app again, e.g. for live mode in a child process."""
    return [sys.executable] if is_packaged() else [sys.executable, "-m", "livetrans"]


def bundled_tool(name: str) -> Path | None:
    """A tool shipped inside the packaged build, or None (source runs use tools on PATH)."""
    if not is_packaged():
        return None
    exe = name + (".exe" if os.name == "nt" else "")
    roots = [Path(sys.executable).resolve().parent, Path(getattr(sys, "_MEIPASS", ""))]
    for root in roots:
        path = root / BUNDLED_TOOLS_DIR / exe
        if path.is_file():
            return path
    return None
