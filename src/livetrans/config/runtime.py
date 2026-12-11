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
    """The command that starts this app again, e.g. for live mode in a child process. A packaged build has
    two executables: the windowed desktop app and the console one; child processes use the console one,
    so their output can be read."""
    if not is_packaged():
        return [sys.executable, "-m", "livetrans"]
    exe = Path(sys.executable)
    console = exe.with_name("livetrans" + exe.suffix)
    return [str(console if console.is_file() else exe)]


def no_window_flags() -> int:
    """subprocess creation flags that keep a child console program from opening a window on Windows."""
    return getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0)


def prepare_ui_process() -> None:
    """Things to do before a user interface takes over the process.

    A windowed build has no stdout/stderr (None), which libraries that print would crash on: point them at
    the null device. Libraries used during a run (tqdm via mlx-whisper / huggingface_hub) create
    multiprocessing locks, which start Python's resource-tracker helper and hand it stderr's descriptor; a
    UI that captures stderr has none, so start the tracker now. Library progress bars are turned off: the
    UI draws its own.
    """
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, Path(os.devnull).open("w", encoding="utf-8"))  # noqa: SIM115 - lives with the app
    os.environ.setdefault("TQDM_DISABLE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    if os.name == "posix":  # Windows has no resource tracker (semaphores are kernel objects there)
        from multiprocessing import resource_tracker

        resource_tracker.ensure_running()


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
