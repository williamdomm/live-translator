"""Subtitle overlay: frameless, translucent, always on top, click-through (PySide6).

Implements the TextSink port. Runs on the Qt thread; the live session drives asyncio from the same
thread through qasync, so `show()` can touch widgets directly.
"""

from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication, QShowEvent
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from livetrans.adapters.overlay.platform import prepare_overlay_window
from livetrans.domain.types import Segment

_STYLE = (
    "QLabel {{ color: {color}; background-color: rgba(0, 0, 0, 165); border-radius: 10px; "
    "padding: 8px 18px; }}"
)


class SubtitleOverlay(QWidget):
    def __init__(
        self,
        *,
        font_pt: int = 26,
        bottom_margin_ratio: float = 0.08,
        hold_s: float = 6.0,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._label = QLabel("", self)
        self._label.setWordWrap(True)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setFont(QFont("", font_pt, QFont.Weight.DemiBold))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._clear)
        self._hold_ms = int(hold_s * 1000)
        self._place(bottom_margin_ratio)

    def _place(self, bottom_margin_ratio: float) -> None:
        screen = QGuiApplication.primaryScreen().geometry()
        width = int(screen.width() * 0.8)
        height = int(screen.height() * 0.18)
        self.setGeometry(
            screen.x() + (screen.width() - width) // 2,
            screen.y() + int(screen.height() * (1 - bottom_margin_ratio)) - height,
            width,
            height,
        )

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt naming
        super().showEvent(event)
        prepare_overlay_window(int(self.winId()), QGuiApplication.platformName())

    def _clear(self) -> None:
        self._label.setText("")
        self._label.setStyleSheet("QLabel { background: transparent; }")

    def set_text(self, text: str, final: bool, rich: bool = False) -> None:
        self._label.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
        self._label.setStyleSheet(_STYLE.format(color="#ffffff" if final else "#d8d8d8"))
        self._label.setText(text)
        self._label.adjustSize()
        self._hide_timer.start(self._hold_ms)


class OverlaySink:
    """TextSink port over the overlay widget (kept separate so it never shadows QWidget.show)."""

    def __init__(self, window: SubtitleOverlay, *, show_source: bool = False) -> None:
        self.window = window
        self.show_source = show_source

    async def show(self, seg: Segment) -> None:
        if seg.translation is None:  # original text, translation on its way: dim italic preview
            self.window.set_text(
                f"<i style='color:#9a9a9a'>{html.escape(seg.text)}</i>", final=False, rich=True
            )
            return
        text = seg.translation
        if self.show_source and seg.is_final:
            escaped = html.escape(text).replace("\n", "<br>")
            self.window.set_text(
                f"{escaped}<br><span style='font-size:70%; color:#bbbbbb'>{html.escape(seg.text)}</span>",
                final=True,
                rich=True,
            )
        else:
            self.window.set_text(text, seg.is_final)
