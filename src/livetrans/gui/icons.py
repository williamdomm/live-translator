"""The app's logo and its small line icons, drawn from SVG in the current theme's colours.

The icons are simple 24-unit line drawings made for this app (round caps, 1.75 stroke), so they stay crisp at
any size and follow light or dark mode."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from livetrans.gui import theme

LOGO = Path(__file__).with_name("assets") / "logo.svg"

_STROKE = {
    "film": '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M10 9.5v5l4.5-2.5z" fill="{c}"/>',
    "live": '<path d="M5 10v4M9 7v10M13 4v16M17 8v8M21 11v2"/>',
    "models": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12L4 7.5"/>',
    "settings": (
        '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>'
    ),
    "upload": '<path d="M12 15V4M7.5 8.5L12 4l4.5 4.5M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
    "add": '<path d="M12 5v14M5 12h14"/>',
    "folder": (
        '<path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2h7.5A2.5 2.5 0 0 1 21 9.5v7'
        'a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 16.5z"/>'
    ),
    "check": '<path d="M5 12.5l4.5 4.5L19 7"/>',
    "download": '<path d="M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19.5h14"/>',
    "sound": '<path d="M4 10v4h3l5 4V6L7 10z"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11"/>',
    "subtitles": '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M7 12.5h10M9 15.5h6"/>',
    "open": '<path d="M14 4h6v6M20 4l-9 9M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4"/>',
}
_FILLED = {
    "play": '<path d="M8 5.5v13l11-6.5z"/>',
    "stop": '<rect x="6.5" y="6.5" width="11" height="11" rx="2"/>',
}


_ROUND = 'stroke-linecap="round" stroke-linejoin="round"'


def _svg(name: str, colour: str) -> str:
    if name in _FILLED:
        body = _FILLED[name]
        attrs = f'fill="{colour}"'
    else:
        body = _STROKE[name].replace("{c}", colour)
        attrs = f'fill="none" stroke="{colour}" stroke-width="1.75" {_ROUND}'
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" {attrs}>{body}</svg>'


def _render(svg: bytes, size: int) -> QPixmap:
    ratio = 2.0
    if (screen := QGuiApplication.primaryScreen()) is not None:
        ratio = max(ratio, screen.devicePixelRatio())
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg)).render(painter, QRectF(0, 0, pixmap.width(), pixmap.height()))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


@cache
def _icon(name: str, colour: str, size: int) -> QIcon:
    return QIcon(_render(_svg(name, colour).encode(), size))


def icon(name: str, role: str = "text", size: int = 18) -> QIcon:
    """A line icon in a theme colour role ("text", "muted", "accent", "white")."""
    colour = "#ffffff" if role == "white" else getattr(theme.tokens(), role)
    return _icon(name, colour, size)


def logo_pixmap(size: int) -> QPixmap:
    return _render(LOGO.read_bytes(), size)


def app_icon() -> QIcon:
    result = QIcon()
    for size in (16, 32, 64, 128, 256, 512):
        result.addPixmap(logo_pixmap(size))
    return result
