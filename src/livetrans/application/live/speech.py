"""Voice-over sink: synthesize and play each translated line, newest first when falling behind."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Any

from livetrans.application.live.echo import EchoGate
from livetrans.domain.ports import FloatArray, Synthesizer
from livetrans.domain.types import Segment

log = logging.getLogger(__name__)
Player = Callable[[FloatArray, int], None]


class VoiceOverSink:
    def __init__(
        self,
        synth: Synthesizer,
        play: Player,
        *,
        gate: EchoGate | None = None,
        ducker: Callable[[], Any] | None = None,
        max_backlog: int = 1,
    ) -> None:
        self.synth, self.play, self.gate = synth, play, gate
        self.ducker = ducker or contextlib.nullcontext
        self.max_backlog = max_backlog
        self._queue: asyncio.Queue[Segment] = asyncio.Queue()
        self._worker: asyncio.Task[None] | None = None
        self.dropped = 0

    async def speak(self, seg: Segment) -> None:
        if not (seg.translation or "").strip():
            return
        while self._queue.qsize() >= self.max_backlog:  # stale lines are worse than missing ones
            self._queue.get_nowait()
            self.dropped += 1
        self._queue.put_nowait(seg)
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while not self._queue.empty():
            seg = self._queue.get_nowait()
            try:
                audio, _ = await asyncio.to_thread(self.synth.synthesize, seg.translation or "")
                duration = len(audio) / self.synth.sample_rate
                if self.gate:
                    self.gate.hold(duration)
                with self.ducker():
                    await asyncio.to_thread(self.play, audio, self.synth.sample_rate)
            except Exception:
                log.exception("voice-over failed for line %d", seg.id)
            finally:
                if self.gate:
                    self.gate.release()

    async def drain(self) -> None:
        if self._worker:
            await self._worker
