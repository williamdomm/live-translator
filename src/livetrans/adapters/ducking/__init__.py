"""Lower other apps' audio while the voice-over speaks."""

from __future__ import annotations

import sys
from typing import Any


def system_ducker() -> Any | None:
    """The ducker class for this operating system, or None where there is none yet (macOS)."""
    if sys.platform == "win32":
        from livetrans.adapters.ducking.windows import PycawDucker

        return PycawDucker
    return None
