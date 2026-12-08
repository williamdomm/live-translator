"""Lower every other app's volume while the voice-over speaks (Windows Core Audio via pycaw)."""

from __future__ import annotations

import os
from types import TracebackType
from typing import Any


class PycawDucker:
    def __init__(self, level: float = 0.3) -> None:
        self.level = level
        self._saved: list[tuple[Any, float]] = []

    def __enter__(self) -> PycawDucker:
        from pycaw.pycaw import AudioUtilities

        me = os.getpid()
        for session in AudioUtilities.GetAllSessions():
            if session.Process is None or session.ProcessId == me:
                continue
            vol = session.SimpleAudioVolume
            current = vol.GetMasterVolume()
            self._saved.append((vol, current))
            vol.SetMasterVolume(current * self.level, None)
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        for vol, level in self._saved:
            vol.SetMasterVolume(level, None)
        self._saved.clear()


class NoDucker:
    def __enter__(self) -> NoDucker:
        return self

    def __exit__(self, *exc: object) -> None:
        return None
