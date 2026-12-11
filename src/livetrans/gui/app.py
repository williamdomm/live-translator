"""The desktop app's window: a sidebar with the four places (translate videos, live, models, settings), a
banner when models are still missing, and the pages."""

from __future__ import annotations

import sys

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from livetrans.config.hardware import detect
from livetrans.config.profiles import Profile, get_profile
from livetrans.config.runtime import prepare_ui_process
from livetrans.config.settings import get_settings
from livetrans.gui.pages.batch import BatchPage
from livetrans.gui.pages.live import LivePage
from livetrans.gui.pages.models import ModelsPage
from livetrans.gui.pages.settings import SettingsPage
from livetrans.gui.theme import stylesheet
from livetrans.gui.widgets import Banner, app_prefs, label
from livetrans.i18n import _, set_language


class MainWindow(QMainWindow):
    def __init__(self, profile: Profile) -> None:
        super().__init__()
        self.profile = profile
        self.prefs = app_prefs()
        self.setWindowTitle("livetrans")
        self.setMinimumSize(980, 680)

        self.batch = BatchPage(profile)
        self.live = LivePage()
        self.models = ModelsPage(profile)
        self.settings = SettingsPage(profile)
        self.models.changed.connect(self._update_banner)
        self.settings.language_changed.connect(lambda _code: relaunch(self))

        self.stack = QStackedWidget()
        self.nav = QButtonGroup(self)
        root = QWidget()
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._sidebar())
        row.addWidget(self._content(), 1)
        self.setCentralWidget(root)

        geometry = self.prefs.value("window/geometry")
        if isinstance(geometry, QByteArray):
            self.restoreGeometry(geometry)
        else:
            self.resize(1180, 780)
        self.show_page(int(str(self.prefs.value("window/page", 0))))
        self._update_banner()

    def _sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 18, 12, 12)
        side.setSpacing(4)
        brand = label("livetrans")
        brand.setObjectName("brand")
        side.addWidget(brand)
        pages = (
            ("🎬  " + _("Translate videos"), self.batch, "Ctrl+1"),
            ("🎧  " + _("Live translation"), self.live, "Ctrl+2"),
            ("🧠  " + _("Models"), self.models, "Ctrl+3"),
            ("⚙️  " + _("Settings"), self.settings, "Ctrl+,"),
        )
        for i, (title, page, keys) in enumerate(pages):
            self.stack.addWidget(page)
            item = QPushButton(title)
            item.setCheckable(True)
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.setToolTip(keys.replace("Ctrl", "⌘" if sys.platform == "darwin" else "Ctrl"))
            self.nav.addButton(item, i)
            side.addWidget(item)
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(lambda i=i: self.show_page(i))
        self.nav.idClicked.connect(self.show_page)
        side.addStretch(1)
        machine = label(detect().describe(), wrap=True)
        machine.setObjectName("machine")
        side.addWidget(machine)
        return sidebar

    def _content(self) -> QWidget:
        right = QWidget()
        column = QVBoxLayout(right)
        column.setContentsMargins(16, 12, 16, 0)
        column.setSpacing(0)
        self.banner = Banner()
        self.banner.action.clicked.connect(self._get_models)
        column.addWidget(self.banner)
        column.addWidget(self.stack, 1)
        return right

    def show_page(self, index: int) -> None:
        index = index if 0 <= index < self.stack.count() else 0
        self.stack.setCurrentIndex(index)
        if button := self.nav.button(index):
            button.setChecked(True)
        if self.stack.currentWidget() is self.models:
            self.models.refresh()

    def _update_banner(self) -> None:
        need = self.models.needed()
        if need:
            size = sum(c.size_mb for c in need) / 1000
            self.banner.show_notice(
                _(
                    "Before the first run, download the models for this computer ({size:.1f} GB, once)."
                ).format(size=size),
                _("Download"),
            )
        else:
            self.banner.hide()

    def _get_models(self) -> None:
        self.show_page(2)
        self.models.download_needed()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        if self.batch._running:
            answer = QMessageBox.question(
                self,
                _("Quit livetrans?"),
                _("Videos are still being translated. Finished work is kept; the rest continues next time."),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.batch._cancel.set()
        self.live.stop()
        self.prefs.setValue("window/geometry", self.saveGeometry())
        self.prefs.setValue("window/page", self.stack.currentIndex())
        event.accept()


_windows: list[MainWindow] = []  # keeps the current window alive


def relaunch(old: MainWindow) -> None:
    """Rebuild the window in the newly chosen language (texts are made when widgets are built)."""
    if old.batch._running:
        QMessageBox.information(old, "livetrans", _("The new language applies after the current run."))
        return
    set_language(get_settings().ui_language)
    old.prefs.setValue("window/geometry", old.saveGeometry())
    window = MainWindow(old.profile)
    window.show_page(3)
    window.show()
    _windows[:] = [window]
    old.live.stop()
    old.hide()
    old.deleteLater()


def run(profile: Profile | None = None) -> int:
    prepare_ui_process()
    QApplication.setApplicationName("livetrans")
    QApplication.setOrganizationName("livetrans")
    app = QApplication.instance() or QApplication(sys.argv)
    assert isinstance(app, QApplication)
    app.setStyleSheet(stylesheet())
    set_language(get_settings().ui_language)
    window = MainWindow(profile or get_profile())
    _windows[:] = [window]
    window.show()
    return app.exec()
