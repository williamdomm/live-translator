"""Look of the desktop app: warm neutrals, one accent colour, serif titles, thin borders and plenty of room.

The same Fusion style is used on macOS and Windows so the app looks alike on both; light or dark follows the
system. Colours are tokens, so a widget asks for a role ("muted", "accent") instead of a hex value."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

SERIF = ["Iowan Old Style", "Charter", "Georgia", "Cambria", "Times New Roman"]


@dataclass(frozen=True)
class Tokens:
    bg: str  # window
    surface: str  # cards, inputs
    sidebar: str
    border: str
    text: str
    muted: str
    accent: str
    accent_hover: str
    accent_soft: str  # selected rows, hover of the drop zone
    hover: str
    ok: str
    error: str
    warning: str


LIGHT = Tokens(
    bg="#faf9f5",
    surface="#ffffff",
    sidebar="#f0eee6",
    border="#e3e0d6",
    text="#1f1e1d",
    muted="#6f6d66",
    accent="#c96442",
    accent_hover="#b3573a",
    accent_soft="#f5e6df",
    hover="#ebe8de",
    ok="#3d7a4f",
    error="#b3382c",
    warning="#946512",
)
DARK = Tokens(
    bg="#262624",
    surface="#30302e",
    sidebar="#1f1e1d",
    border="#403f3b",
    text="#f4f3ee",
    muted="#a6a49c",
    accent="#d97757",
    accent_hover="#e58a6c",
    accent_soft="#3d302a",
    hover="#383734",
    ok="#7bc28e",
    error="#f08a7e",
    warning="#e0b25c",
)


def _system_dark() -> bool:
    hints = QGuiApplication.styleHints()
    scheme = hints.colorScheme() if hasattr(hints, "colorScheme") else None
    if scheme is not None and scheme.name in ("Dark", "Light"):
        return bool(scheme.name == "Dark")
    return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


class _State:
    tokens: Tokens = LIGHT


def tokens() -> Tokens:
    return _State.tokens


def color(role: str) -> QColor:
    return QColor(getattr(_State.tokens, role))


def status_color(kind: str) -> QColor:
    return color({"ok": "ok", "error": "error", "warning": "warning", "running": "accent"}.get(kind, "muted"))


def apply(app: QApplication, *, dark: bool | None = None) -> None:
    """Style, palette and stylesheet for the whole app (`dark`: force a scheme, for screenshots)."""
    _State.tokens = DARK if (_system_dark() if dark is None else dark) else LIGHT
    t = _State.tokens
    app.setStyle("Fusion")
    palette = QPalette()
    for role, value in (
        (QPalette.ColorRole.Window, t.bg),
        (QPalette.ColorRole.WindowText, t.text),
        (QPalette.ColorRole.Base, t.surface),
        (QPalette.ColorRole.AlternateBase, t.bg),
        (QPalette.ColorRole.Text, t.text),
        (QPalette.ColorRole.Button, t.surface),
        (QPalette.ColorRole.ButtonText, t.text),
        (QPalette.ColorRole.Highlight, t.accent),
        (QPalette.ColorRole.HighlightedText, "#ffffff"),
        (QPalette.ColorRole.ToolTipBase, t.text),
        (QPalette.ColorRole.ToolTipText, t.bg),
        (QPalette.ColorRole.PlaceholderText, t.muted),
        (QPalette.ColorRole.Link, t.accent),
        (QPalette.ColorRole.Mid, t.border),
    ):
        palette.setColor(role, QColor(value))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.muted))
    app.setPalette(palette)
    font = app.font()
    font.setPointSize(13)
    app.setFont(font)
    app.setStyleSheet(stylesheet(t))


def _icons(t: Tokens) -> dict[str, str]:
    """Small glyphs the stylesheet points at (check mark, chevron), drawn in this scheme's colours and saved
    as PNG (plus @2x for sharp screens): a packaged app may lack Qt's SVG image plugin, but it always has
    the SVG renderer the app imports."""
    from PySide6.QtCore import QByteArray, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    folder = Path(tempfile.gettempdir()) / "livetrans-ui"
    folder.mkdir(exist_ok=True)
    head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    line = 'fill="none" stroke-linecap="round" stroke-linejoin="round"'
    svgs = {
        "check": f'{head}<path d="M3.5 8.5l3 3 6-7" {line} stroke="#ffffff" stroke-width="2"/></svg>',
        "chevron": f'{head}<path d="M4 6l4 4 4-4" {line} stroke="{t.muted}" stroke-width="1.6"/></svg>',
    }
    paths = {}
    for name, svg in svgs.items():
        stem = folder / f"{name}-{t.muted.lstrip('#')}"
        for suffix, size in (("", 16), ("@2x", 32)):
            out = Path(f"{stem}{suffix}.png")
            if out.exists():
                continue
            image = QImage(size, size, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size, size))
            painter.end()
            image.save(str(out))
        paths[name] = Path(f"{stem}.png").as_posix()
    return paths


def stylesheet(t: Tokens | None = None) -> str:
    t = t or _State.tokens
    serif = ", ".join(f'"{f}"' for f in SERIF) + ", serif"
    mono = '"SF Mono", Menlo, Consolas, monospace'
    icon = _icons(t)
    return f"""
    QWidget {{ color: {t.text}; }}
    QMainWindow, QScrollArea, #page {{ background: {t.bg}; }}
    QToolTip {{ background: {t.text}; color: {t.bg}; border: none; padding: 6px 8px; }}

    #sidebar {{ background: {t.sidebar}; border-right: 1px solid {t.border}; }}
    #brand {{ font-family: {serif}; font-size: 22px; background: transparent; }}
    #sidebar QPushButton {{
        text-align: left; padding: 9px 12px; border: 1px solid transparent; border-radius: 9px;
        font-size: 14px; background: transparent;
    }}
    #sidebar QPushButton:hover {{ background: {t.hover}; }}
    #sidebar QPushButton:checked {{ background: {t.surface}; font-weight: 600; border-color: {t.border}; }}
    #machine {{ color: {t.muted}; padding: 8px 12px; font-size: 12px; background: transparent; }}

    QLabel {{ background: transparent; }}
    QLabel[role="title"] {{ font-family: {serif}; font-size: 30px; }}
    QLabel[role="subtitle"] {{ color: {t.muted}; font-size: 14px; }}
    QLabel[role="section"] {{ font-size: 14px; font-weight: 600; }}
    QLabel[role="hint"], QLabel[role="muted"] {{ color: {t.muted}; font-size: 12px; }}
    QLabel[role="name"] {{ font-weight: 600; }}
    QLabel[role="ok"] {{ color: {t.ok}; font-size: 12px; font-weight: 600; }}
    QLabel[role="error"] {{ color: {t.error}; font-size: 12px; font-weight: 600; }}
    QLabel[role="warning"] {{ color: {t.warning}; font-size: 12px; }}
    QLabel[role="running"] {{ color: {t.text}; font-size: 12px; }}

    QFrame[role="card"] {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 14px; }}
    QFrame[role="banner"] {{ background: {t.accent_soft}; border-radius: 12px; }}

    #dropzone {{ border: 1px dashed {t.muted}; border-radius: 16px; background: transparent; }}
    #dropzone[active="true"] {{ border: 2px solid {t.accent}; background: {t.accent_soft}; }}
    #dropTitle {{ font-family: {serif}; font-size: 21px; }}

    QPushButton {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 9px; padding: 7px 14px;
    }}
    QPushButton:hover {{ background: {t.hover}; }}
    QPushButton:disabled {{ color: {t.muted}; }}
    QPushButton[role="primary"] {{
        background: {t.accent}; color: white; border: none; border-radius: 10px;
        padding: 10px 28px; font-size: 14px; font-weight: 600;
    }}
    QPushButton[role="primary"]:hover {{ background: {t.accent_hover}; }}
    QPushButton[role="primary"]:disabled {{ background: {t.border}; color: {t.muted}; }}
    QPushButton[role="danger"] {{
        background: {t.text}; color: {t.bg}; border: none; border-radius: 10px;
        padding: 10px 28px; font-size: 14px; font-weight: 600;
    }}
    QPushButton[role="link"] {{ background: transparent; border: none; color: {t.accent}; padding: 4px 2px; }}
    QPushButton[role="choice"] {{
        text-align: left; padding: 16px; border: 1px solid {t.border}; border-radius: 14px;
        background: {t.surface}; font-size: 14px;
    }}
    QPushButton[role="choice"]:checked {{ border: 2px solid {t.accent}; background: {t.accent_soft}; }}

    QComboBox {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; padding: 6px 10px;
        min-width: 160px;
    }}
    QComboBox:hover {{ border-color: {t.muted}; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: url("{icon["chevron"]}"); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{
        background: {t.surface}; border: 1px solid {t.border}; outline: none; padding: 4px;
        selection-background-color: {t.accent_soft}; selection-color: {t.text};
    }}
    QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
    QCheckBox::indicator {{
        width: 16px; height: 16px; border: 1.5px solid {t.muted}; border-radius: 5px; background: {t.surface};
    }}
    QCheckBox::indicator:checked {{
        background: {t.accent}; border-color: {t.accent}; image: url("{icon["check"]}");
    }}
    QCheckBox::indicator:disabled {{ border-color: {t.border}; background: {t.hover}; }}
    QRadioButton::indicator {{
        width: 14px; height: 14px; border: 1.5px solid {t.muted}; border-radius: 8px; background: {t.surface};
    }}
    QRadioButton::indicator:checked {{
        width: 7px; height: 7px; border: 5px solid {t.accent}; border-radius: 8px; background: #ffffff;
    }}

    QTableWidget {{
        background: {t.surface}; border: none; gridline-color: transparent; outline: none;
        selection-background-color: {t.accent_soft}; selection-color: {t.text};
    }}
    QTableWidget::item {{ border-bottom: 1px solid {t.border}; }}
    QHeaderView::section {{
        background: {t.surface}; color: {t.muted}; border: none; border-bottom: 1px solid {t.border};
        padding: 6px 10px; font-size: 12px; font-weight: 600; text-align: left;
    }}

    QProgressBar {{
        border: none; border-radius: 3px; background: {t.hover}; max-height: 6px; min-height: 6px;
    }}
    QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
    QProgressBar[state="ok"]::chunk {{ background: {t.ok}; }}

    QPlainTextEdit {{
        background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; padding: 8px;
        font-family: {mono}; font-size: 12px;
    }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; border: none; }}
    QScrollBar::handle:vertical {{
        background: {t.border}; border-radius: 4px; min-height: 30px; margin: 0 2px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {t.muted}; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QToolButton {{ background: transparent; border: none; color: {t.muted}; font-weight: 600; }}
    QMenu {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {t.accent_soft}; color: {t.text}; }}
    """
