"""Small building blocks shared by the pages."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSettings, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QScrollBar,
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


ICON_ROLE = {"primary": "white", "danger": "bg", "link": "accent"}  # icon colour on each button style


def button(
    text: str,
    role: str | None = None,
    on_click: Callable[[], object] | None = None,
    *,
    icon_name: str | None = None,
) -> QPushButton:
    widget = QPushButton(text)
    if role:
        widget.setProperty("role", role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        set_icon(widget, icon_name)
    if on_click:
        widget.clicked.connect(lambda _checked=False: on_click())
    return widget


def set_icon(widget: QPushButton, name: str) -> None:
    """Give a button a line icon in the colour that suits its style."""
    from livetrans.gui.icons import icon

    widget.setIcon(icon(name, ICON_ROLE.get(str(widget.property("role") or ""), "text"), 16))
    widget.setIconSize(QSize(16, 16))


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


class OverlayScrollBar(QScrollBar):
    """A vertical scroll bar drawn over the right edge of a scroll area instead of beside it, so the content
    keeps its width when the bar appears (as on macOS). It mirrors the area's own (hidden) bar; the mouse
    wheel and keyboard keep working through that bar."""

    def __init__(self, area: QAbstractScrollArea) -> None:
        super().__init__(Qt.Orientation.Vertical, area)
        self.setObjectName("overlayScroll")
        self.area = area
        self.native = area.verticalScrollBar()
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.native.rangeChanged.connect(self._sync)
        self.native.valueChanged.connect(self.setValue)
        self.valueChanged.connect(self.native.setValue)
        area.installEventFilter(self)
        area.viewport().installEventFilter(self)
        self._sync()

    def _sync(self, *_: object) -> None:
        self.setRange(self.native.minimum(), self.native.maximum())
        self.setPageStep(self.native.pageStep())
        self.setSingleStep(self.native.singleStep())
        self.setValue(self.native.value())
        self.setVisible(self.native.maximum() > 0)
        self._place()

    def _place(self) -> None:
        viewport = self.area.viewport().geometry()
        width = 10
        self.setGeometry(
            viewport.right() - width - 1, viewport.top() + 2, width, max(viewport.height() - 4, 0)
        )
        self.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self._sync()
        return False


def overlay_scrolling(area: QAbstractScrollArea) -> QAbstractScrollArea:
    """Give a scroll area an overlay scroll bar (see OverlayScrollBar); returns the area."""
    area.setProperty("overlay", OverlayScrollBar(area))
    return area


class Page(QScrollArea):
    """A page: title, one-line explanation, then its content; scrolls when the window is small. The scroll
    bar floats over the right margin, so the page never narrows when it appears."""

    def __init__(self, title: str, subtitle: str) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        overlay_scrolling(self)
        inner = QWidget()
        inner.setObjectName("page")
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(36, 30, 36, 28)
        self.body.setSpacing(16)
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
        self.setMinimumHeight(170)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        from livetrans.gui.icons import icon

        glyph = QLabel()
        glyph.setPixmap(icon("upload", "accent", 30).pixmap(30, 30))
        glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel(_("Drop videos or folders here"))
        title.setObjectName("dropTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = label(_("MKV, MP4, AVI, MOV… Subtitles next to a video are used when there are any."), "hint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        buttons = QHBoxLayout()
        buttons.setAlignment(Qt.AlignmentFlag.AlignCenter)
        buttons.addWidget(button(_("Add videos…"), on_click=on_add_files, icon_name="add"))
        buttons.addWidget(button(_("Add a folder…"), on_click=on_add_folder, icon_name="folder"))
        layout.setSpacing(8)
        for w in (glyph, title, hint):
            layout.addWidget(w)
        layout.addSpacing(4)
        layout.addLayout(buttons)
        self._large = (glyph, hint)

    def set_compact(self, compact: bool) -> None:
        """A slim bar once videos are listed, so the list gets the room."""
        for w in self._large:
            w.setVisible(not compact)
        self.setMinimumHeight(84 if compact else 170)

    def set_active(self, active: bool) -> None:
        """Highlight the zone while files are dragged over it, or over the page that owns it."""
        self.setProperty("active", "true" if active else "false")
        restyle(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt override
        if dropped_paths(event):
            event.acceptProposedAction()
            self.set_active(True)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 - Qt override
        self.set_active(False)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt override
        self.set_active(False)
        if paths := dropped_paths(event):
            self.dropped.emit(paths)
            event.acceptProposedAction()


def dropped_paths(event: QDragEnterEvent | QDropEvent) -> list[Path]:
    """Local files and folders carried by a drag (links and text are ignored)."""
    data = event.mimeData()
    return [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()] if data.hasUrls() else []


class ElidedLabel(QLabel):
    """One line of text that never widens its container: what does not fit ends in "…", and the whole
    text shows on hover."""

    def __init__(self, text: str = "", role: str | None = None) -> None:
        super().__init__()
        if role:
            self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(1)
        self._full = ""
        self.extra_tip = ""  # added under the full text in the tooltip (e.g. the file's folder)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        self._full = text
        self._fit()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(self.width(), 1))
        super().setText(shown)
        tip = self._full if shown != self._full else ""
        self.setToolTip("\n".join(t for t in (tip, self.extra_tip) if t))


class VideoCell(QWidget):
    """A queue row's first column: the file name, and what is known about it below in a quieter tone.
    Long names end in "…" instead of widening the list; hovering shows the whole name and its folder."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(2)
        self.name = ElidedLabel(name, "name")
        self.meta = ElidedLabel("", "muted")
        layout.addWidget(self.name)
        layout.addWidget(self.meta)


class ProgressCell(QWidget):
    """A queue row's progress: a status line and, while it runs or once done, a thin bar."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 14, 8)
        layout.setSpacing(5)
        self.text = label("", "muted")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.hide()
        layout.addWidget(self.text)
        layout.addWidget(self.bar)

    def show_state(self, text: str, kind: str, fraction: float | None = None) -> None:
        """`kind`: idle | running | ok | error | warning; `fraction` (0-1) shows the bar."""
        self.text.setText(text)
        self.text.setProperty("role", {"idle": "muted"}.get(kind, kind))
        restyle(self.text)
        self.bar.setVisible(fraction is not None)
        if fraction is not None:
            self.bar.setValue(round(1000 * max(0.0, min(1.0, fraction))))
            self.bar.setProperty("state", "ok" if kind == "ok" else "")
            restyle(self.bar)


def choice_button(title: str, text: str, icon_name: str | None = None) -> QPushButton:
    """A large selectable card: an icon, a bold title and a quieter line under it."""
    from livetrans.gui.icons import icon

    card = QPushButton()
    card.setProperty("role", "choice")
    card.setCheckable(True)
    card.setCursor(Qt.CursorShape.PointingHandCursor)
    card.setMinimumHeight(78)
    row = QHBoxLayout(card)
    row.setContentsMargins(16, 12, 16, 12)
    row.setSpacing(14)
    if icon_name:
        glyph = QLabel()
        glyph.setPixmap(icon(icon_name, "accent", 26).pixmap(26, 26))
        glyph.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(glyph, 0, Qt.AlignmentFlag.AlignTop)
    texts = QVBoxLayout()
    texts.setSpacing(3)
    for w in (label(title, "name"), label(text, "muted", wrap=True)):
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        texts.addWidget(w)
    row.addLayout(texts, 1)
    return card


def log_panel(view: QPlainTextEdit) -> QWidget:
    """A read-only log with a "Copy" link above it, for pasting into a bug report."""
    panel = QWidget()
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    row = QHBoxLayout()
    row.addStretch(1)
    copy = button(_("Copy"), "link")

    def copy_log() -> None:
        QApplication.clipboard().setText(view.toPlainText())
        copy.setText(_("Copied"))

    copy.clicked.connect(copy_log)
    view.textChanged.connect(lambda: copy.setText(_("Copy")))
    row.addWidget(copy)
    layout.addLayout(row)
    layout.addWidget(view)
    return panel
