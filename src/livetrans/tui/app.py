"""The Textual application: home → batch / live / models."""

from __future__ import annotations

import logging
from typing import ClassVar

from textual.app import App
from textual.notifications import SeverityLevel

from livetrans.config.profiles import Profile, get_profile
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
    SUB_TITLE = "dịch phim ngay trên máy"
    SCREENS: ClassVar = {"home": HomeScreen, "batch": BatchScreen, "live": LiveScreen, "models": ModelsScreen}

    def __init__(self, profile: Profile | None = None) -> None:
        super().__init__()
        self.profile = profile or get_profile()

    def on_mount(self) -> None:
        self.theme = "tokyo-night"
        root = logging.getLogger()
        self._saved_handlers = root.handlers[:]
        root.handlers = [_NotifyHandler(self)]  # console handlers would draw over the screen
        self.push_screen("home")

    def on_unmount(self) -> None:
        logging.getLogger().handlers = self._saved_handlers


def run(profile: Profile | None = None) -> None:
    LivetransApp(profile).run()
