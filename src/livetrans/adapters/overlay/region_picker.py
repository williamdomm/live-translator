"""Let the user drag a rectangle around the video's subtitle area (PySide6 QRubberBand).

Returns physical-pixel coordinates (what mss captures), converting from Qt's logical pixels with the
screen's device pixel ratio (Retina / Windows display scaling).
"""

from __future__ import annotations

from PySide6.QtCore import QEventLoop, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QRubberBand, QWidget

from livetrans.adapters.capture.screen import ScreenRegion
from livetrans.i18n import _


class _Picker(QWidget):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        screen = QGuiApplication.primaryScreen()
        self.setGeometry(screen.geometry())
        self._ratio = screen.devicePixelRatio()
        self._band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self._origin = QPoint()
        self.result: ScreenRegion | None = None
        self.loop = QEventLoop()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 90))
        painter.setPen(QColor("white"))
        painter.drawText(
            self.rect().adjusted(0, 40, 0, 0),
            Qt.AlignmentFlag.AlignHCenter,
            _("Drag around the video's subtitles · Esc to cancel"),
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._origin = event.position().toPoint()
        self._band.setGeometry(QRect(self._origin, QSize()))
        self._band.show()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._band.setGeometry(QRect(self._origin, event.position().toPoint()).normalized())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        rect = self._band.geometry()
        if rect.width() > 20 and rect.height() > 10:
            top_left = self.mapToGlobal(rect.topLeft())
            r = self._ratio
            self.result = ScreenRegion(
                round(top_left.x() * r),
                round(top_left.y() * r),
                round(rect.width() * r),
                round(rect.height() * r),
            )
        self.close()
        self.loop.quit()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            self.loop.quit()


def pick_region() -> ScreenRegion | None:
    """Blocks (nested Qt event loop) until the user has dragged a rectangle or pressed Esc."""
    picker = _Picker()
    picker.showFullScreen()
    picker.loop.exec()
    return picker.result
