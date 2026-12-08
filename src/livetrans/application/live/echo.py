"""Stop the app from transcribing its own voice-over.

On Windows the loopback hears everything on the output device, including our TTS. The voice-over sink
opens the gate while it plays (plus a short tail); the segmenter drops audio while the gate is open.
(macOS capture excludes this process at the OS level, so the gate simply never opens there.)
"""

from __future__ import annotations

from livetrans.domain.types import now


class EchoGate:
    def __init__(self, tail_s: float = 0.3) -> None:
        self.tail_s = tail_s
        self._until = 0.0

    def hold(self, seconds: float) -> None:
        self._until = max(self._until, now() + seconds + self.tail_s)

    def release(self) -> None:
        self._until = now() + self.tail_s

    @property
    def active(self) -> bool:
        return now() < self._until
