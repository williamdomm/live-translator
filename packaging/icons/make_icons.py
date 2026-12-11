"""Render the app logo (src/livetrans/gui/assets/logo.svg) into the icon files the installers use.

    uv run python packaging/icons/make_icons.py

Writes packaging/macos/livetrans.icns (needs macOS `iconutil`) and packaging/windows/livetrans.ico. Run it
again after changing the logo; the outputs are committed so builds need no extra tools."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[2]
LOGO = ROOT / "src" / "livetrans" / "gui" / "assets" / "logo.svg"


def render(size: int, out: Path) -> None:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(LOGO.read_bytes())).render(painter, QRectF(0, 0, size, size))
    painter.end()
    image.save(str(out))


def main() -> None:
    _app = QGuiApplication(sys.argv)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        big = work / "1024.png"
        render(1024, big)
        Image.open(big).save(
            ROOT / "packaging" / "windows" / "livetrans.ico",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
        if shutil.which("iconutil"):
            iconset = work / "livetrans.iconset"
            iconset.mkdir()
            for points in (16, 32, 128, 256, 512):
                render(points, iconset / f"icon_{points}x{points}.png")
                render(points * 2, iconset / f"icon_{points}x{points}@2x.png")
            out = ROOT / "packaging" / "macos" / "livetrans.icns"
            subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
    print("icons written")


if __name__ == "__main__":
    main()
