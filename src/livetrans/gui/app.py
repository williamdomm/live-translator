"""The desktop app's window: a sidebar with the four places (translate videos, live, models, settings), a
banner when models are still missing, and the pages."""

from __future__ import annotations

import sys

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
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
from livetrans.gui import theme
from livetrans.gui.icons import app_icon, icon, logo_pixmap
from livetrans.gui.pages.batch import BatchPage
from livetrans.gui.pages.live import LivePage
from livetrans.gui.pages.models import ModelsPage
from livetrans.gui.pages.settings import SettingsPage
from livetrans.gui.widgets import Banner, app_prefs, label
from livetrans.i18n import _, set_language


class MainWindow(QMainWindow):
    def __init__(self, profile: Profile) -> None:
        super().__init__()
        self.profile = profile
        self.rebuild_pending = False
        self.prefs = app_prefs()
        self.setWindowTitle("livetrans")
        self.setMinimumSize(980, 680)

        self.batch = BatchPage(profile)
        self.live = LivePage()
        self.models = ModelsPage(profile)
        self.settings = SettingsPage(profile)
        self.models.changed.connect(self._update_banner)
        self.settings.out_dir_changed.connect(self.batch.set_out_dir)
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
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(10, 0, 0, 16)
        brand_row.setSpacing(10)
        mark = QLabel()
        mark.setPixmap(logo_pixmap(28))
        brand = label("livetrans")
        brand.setObjectName("brand")
        brand_row.addWidget(mark)
        brand_row.addWidget(brand)
        brand_row.addStretch(1)
        side.addLayout(brand_row)
        pages = (
            (_("Translate videos"), self.batch, "Ctrl+1", "film"),
            (_("Live translation"), self.live, "Ctrl+2", "live"),
            (_("Models"), self.models, "Ctrl+3", "models"),
            (_("Settings"), self.settings, "Ctrl+,", "settings"),
        )
        for i, (title, page, keys, glyph) in enumerate(pages):
            self.stack.addWidget(page)
            item = QPushButton(title)
            item.setIcon(nav_icon(glyph))
            item.setIconSize(QSize(18, 18))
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
            self.setWindowTitle(f"{button.text()} — livetrans")  # shown by ⌘Tab / Alt+Tab and the Window menu
        if self.stack.currentWidget() is self.models:
            self.models.refresh()
        elif self.stack.currentWidget() is self.settings:
            self.settings.refresh()

    def busy(self) -> bool:
        """A run, a live session or a download is going on: rebuilding the window would cut it off."""
        return self.batch._running or self.live._proc is not None or self.models._busy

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


def nav_icon(name: str) -> QIcon:
    """A sidebar icon: quiet when the page is not shown, in the accent colour when it is."""
    result = QIcon()
    result.addPixmap(icon(name, "muted", 18).pixmap(18, 18), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(icon(name, "accent", 18).pixmap(18, 18), QIcon.Mode.Normal, QIcon.State.On)
    return result


_windows: list[MainWindow] = []  # keeps the current window alive


def relaunch(old: MainWindow, *, tell: bool = True) -> None:
    """Rebuild the window in the newly chosen language (texts are made when widgets are built), on the same
    page and with the same queue. While something runs in the window it is left alone and rebuilt after."""
    if old.busy():
        if tell:
            QMessageBox.information(old, "livetrans", _("The new language applies after the current run."))
        if not old.rebuild_pending:
            old.rebuild_pending = True
            QTimer.singleShot(1000, lambda: _retry(old))
        return
    set_language(get_settings().ui_language)
    old.prefs.setValue("window/geometry", old.saveGeometry())
    window = MainWindow(old.profile)
    window.batch.add_paths(old.batch.queued())
    window.show_page(old.stack.currentIndex())
    window.show()
    _windows[:] = [window]
    old.hide()
    old.deleteLater()


def _retry(old: MainWindow) -> None:
    old.rebuild_pending = False
    if old.isVisible():  # not closed meanwhile
        relaunch(old, tell=False)


def follow_system_colours(app: QApplication, *, dark: bool | None = None) -> None:
    """The system switched between light and dark while the app is open. Colours change at once; the icons,
    drawn in the old colours, follow when the window is rebuilt (after anything that is running)."""
    before = theme.tokens()
    theme.apply(app, dark=dark)
    if theme.tokens() is not before and _windows:
        relaunch(_windows[0], tell=False)


def run(profile: Profile | None = None) -> int:
    prepare_ui_process()
    QApplication.setApplicationName("livetrans")
    QApplication.setOrganizationName("livetrans")
    app = QApplication.instance() or QApplication(sys.argv)
    assert isinstance(app, QApplication)
    theme.apply(app)
    app.setWindowIcon(app_icon())
    set_language(get_settings().ui_language)
    window = MainWindow(profile or get_profile())
    _windows[:] = [window]
    window.show()
    app.styleHints().colorSchemeChanged.connect(lambda _scheme: follow_system_colours(app))
    return app.exec()
