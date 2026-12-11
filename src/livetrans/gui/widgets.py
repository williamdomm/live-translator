"""Small building blocks shared by the pages."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from livetrans.i18n import _


def label(text: str, role: str | None = None, *, wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def button(text: str, role: str | None = None, on_click: Callable[[], object] | None = None) -> QPushButton:
    widget = QPushButton(text)
    if role:
        widget.setProperty("role", role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click:
        widget.clicked.connect(lambda _checked=False: on_click())
    return widget


def form_layout() -> QFormLayout:
    """Labels and fields aligned left, fields as wide as they need, the same on every platform."""
    form = QFormLayout()
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
    form.setHorizontalSpacing(18)
    form.setVerticalSpacing(10)
    return form


def app_prefs() -> QSettings:
    """Window and form choices of the desktop app (an INI file in the user's config folder)."""
    return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "livetrans", "desktop")


def pref_bool(prefs: QSettings, key: str, default: bool) -> bool:
    """A saved yes/no (QSettings returns "true"/"false" strings on some platforms)."""
    value = prefs.value(key, default)
    return value in (True, "true", "1", 1)


def restyle(widget: QWidget) -> None:
    """Apply a changed dynamic property (role, active) to the stylesheet."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def open_path(path: Path) -> None:
    """Show a folder (or a file's folder) in Finder / Explorer."""
    folder = path if path.is_dir() else path.parent
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class Page(QScrollArea):
    """A page: title, one-line explanation, then its content; scrolls when the window is small."""

    def __init__(self, title: str, subtitle: str) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(28, 24, 28, 24)
        self.body.setSpacing(14)
        self.body.addWidget(label(title, "title"))
        self.body.addWidget(label(subtitle, "subtitle", wrap=True))
        self.setWidget(inner)


class Card(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "card")
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(16, 14, 16, 14)
        self.layout_.setSpacing(10)


class Banner(QFrame):
    """A notice with an optional action button, shown above the pages (e.g. models still to download)."""

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "banner")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 10, 10)
        self.text = label("", wrap=True)
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.action = button("", "primary")
        row.addWidget(self.text)
        row.addWidget(self.action)
        self.hide()

    def show_notice(self, text: str, action: str | None = None) -> None:
        self.text.setText(text)
        self.action.setVisible(bool(action))
        if action:
            self.action.setText(action)
        self.show()


class Collapsible(QWidget):
    """A section that opens on click ("More options", "Details")."""

    def __init__(self, title: str, content: QWidget, *, opened: bool = False) -> None:
        super().__init__()
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(opened)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.toggle.setStyleSheet("QToolButton { border: none; font-weight: 600; }")
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.content = content
        content.setVisible(opened)
        self.toggle.toggled.connect(self._toggled)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toggle)
        layout.addWidget(content)

    def _toggled(self, opened: bool) -> None:
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.content.setVisible(opened)


class DropZone(QFrame):
    """Drop videos or folders here; the buttons open the system's file chooser."""

    dropped = Signal(list)  # list[Path]

    def __init__(self, on_add_files: Callable[[], object], on_add_folder: Callable[[], object]) -> None:
        super().__init__()
        self.setObjectName("dropzone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon = QLabel("🎬")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet("font-size: 34px;")
        title = QLabel(_("Drop videos or folders here"))
        title.setObjectName("dropTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = label(_("MKV, MP4, AVI, MOV… Subtitles next to a video are used when there are any."), "hint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        buttons = QHBoxLayout()
        buttons.setAlignment(Qt.AlignmentFlag.AlignCenter)
        buttons.addWidget(button(_("Add videos…"), on_click=on_add_files))
        buttons.addWidget(button(_("Add a folder…"), on_click=on_add_folder))
        for w in (icon, title, hint):
            layout.addWidget(w)
        layout.addLayout(buttons)
        self._large = (icon, hint)

    def set_compact(self, compact: bool) -> None:
        """A slim bar once videos are listed, so the list gets the room."""
        for w in self._large:
            w.setVisible(not compact)
        self.setMinimumHeight(80 if compact else 150)

    def _set_active(self, active: bool) -> None:
        self.setProperty("active", "true" if active else "false")
        restyle(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_active(True)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 - Qt override
        self._set_active(False)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt override
        self._set_active(False)
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.dropped.emit(paths)
            event.acceptProposedAction()
