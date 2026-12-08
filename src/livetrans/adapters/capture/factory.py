"""Pick the system-audio capture for this OS."""

from __future__ import annotations

import sys
from typing import Any

from livetrans.errors import UnsupportedError


def system_audio() -> Any:
    if sys.platform == "win32":
        from livetrans.adapters.capture.loopback_soundcard import SoundcardLoopback

        return SoundcardLoopback()
    if sys.platform == "darwin":
        from livetrans.adapters.capture.loopback_macos import ScreenCaptureKitLoopback

        return ScreenCaptureKitLoopback()
    raise UnsupportedError("system audio capture is implemented for Windows and macOS only")
