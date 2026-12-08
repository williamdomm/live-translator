"""Grab a screen region with mss (Windows GDI / macOS CoreGraphics).

DRM-protected video (Netflix etc.) is usually captured as a black frame: use a subtitle file / browser
extension source for those.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt


@dataclass(frozen=True)
class ScreenRegion:
    left: int
    top: int
    width: int
    height: int


class ScreenGrabber:
    """mss handles are per thread, so one is kept per calling thread."""

    def __init__(self) -> None:
        self._local = threading.local()

    def grab(self, region: ScreenRegion) -> npt.NDArray[np.uint8]:
        import mss

        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = self._local.sct = mss.mss()
        shot = sct.grab(
            {"left": region.left, "top": region.top, "width": region.width, "height": region.height}
        )
        bgra = np.asarray(shot, dtype=np.uint8)
        return np.ascontiguousarray(bgra[:, :, 2::-1])  # BGRA -> RGB
