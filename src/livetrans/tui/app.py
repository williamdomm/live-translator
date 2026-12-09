"""The Textual application: home → batch / live / models."""

from __future__ import annotations

import logging
import os
from typing import ClassVar

from textual.app import App
from textual.notifications import SeverityLevel

from livetrans.config.profiles import Profile, get_profile
from livetrans.config.settings import get_settings
from livetrans.i18n import _, set_language
from livetrans.tui.batch import BatchScreen
from livetrans.tui.home import HomeScreen
from livetrans.tui.live import LiveScreen
from livetrans.tui.models import ModelsScreen


class _NotifyHandler(logging.Handler):
    """Show warnings from the application layer as toasts instead of printing over the UI."""

    def __init__(self, app: App[None]) -> None:
        super().__init__(level=logging.WARNING)
        self.app = app

    def emit(self, record: logging.LogRecord) -> None:
        severity: SeverityLevel = "error" if record.levelno >= logging.ERROR else "warning"
        message = record.getMessage()
        try:
            self.app.call_from_thread(self.app.notify, message, severity=severity, timeout=8)
        except RuntimeError:  # already on the UI thread
            self.app.notify(message, severity=severity, timeout=8)


class LivetransApp(App[None]):
    CSS_PATH = "app.tcss"
    TITLE = "livetrans"
    SCREENS: ClassVar = {"home": HomeScreen, "batch": BatchScreen, "live": LiveScreen, "models": ModelsScreen}

    def __init__(self, profile: Profile | None = None) -> None:
        super().__init__()
        self.profile = profile or get_profile()
        self.sub_title = _("translate films on this machine")

    def on_mount(self) -> None:
        self.theme = "tokyo-night"
        root = logging.getLogger()
        self._saved_handlers = root.handlers[:]
        root.handlers = [_NotifyHandler(self)]  # console handlers would draw over the screen
        self.push_screen("home")

    def on_unmount(self) -> None:
        logging.getLogger().handlers = self._saved_handlers


def prepare_process() -> None:
    """Things that must happen before Textual takes over stdout/stderr.

    Libraries used during a run (tqdm via mlx-whisper / huggingface_hub) create multiprocessing locks,
    which start Python's resource-tracker helper process and hand it stderr's file descriptor. Inside
    the UI stderr is captured and has no descriptor, so that start fails ("bad value(s) in fds_to_keep").
    Start the tracker now, and turn library progress bars off: the UI draws its own.
    """
    os.environ.setdefault("TQDM_DISABLE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    if os.name == "posix":  # Windows has no resource tracker (semaphores are kernel objects there)
        from multiprocessing import resource_tracker

        resource_tracker.ensure_running()


RELAUNCH = "relaunch"


def run(profile: Profile | None = None) -> None:
    """Run the UI. Changing the UI language exits with RELAUNCH: screens build their text when their
    modules load, so the screen modules are reloaded in the new language and the app starts again."""
    import importlib
    import sys

    prepare_process()
    app: LivetransApp = LivetransApp(profile)
    while app.run() == RELAUNCH:
        set_language(get_settings().ui_language)
        for name in ("tui.labels", "tui.home", "tui.batch", "tui.live", "tui.models", "tui.app"):
            importlib.reload(sys.modules[f"livetrans.{name}"])
        app = sys.modules["livetrans.tui.app"].LivetransApp(app.profile)
