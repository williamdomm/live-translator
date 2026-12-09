"""Play an audio file into the live pipeline as if it were system audio (benchmarks, demos, CI).

Cross-platform and needs no capture permission. `realtime=True` paces chunks by the wall clock, so
latencies measured downstream are what a viewer would see.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import numpy as np

from livetrans.domain.types import AudioChunk, now

SR = 16_000


class FileAudioSource:
    def __init__(
        self,
        path: Path,
        *,
        realtime: bool = True,
        chunk_s: float = 0.1,
        limit_s: float | None = None,
        tail_silence_s: float = 1.5,
    ) -> None:
        self.path, self.realtime, self.chunk_s = path, realtime, chunk_s
        self.limit_s, self.tail_silence_s = limit_s, tail_silence_s

    def _load(self) -> np.ndarray:
        import soundfile as sf

        audio, sr = sf.read(str(self.path), dtype="float32", always_2d=True)
        mono = audio.mean(axis=1)
        if sr != SR:
            import soxr

            mono = soxr.resample(mono, sr, SR)
        if self.limit_s:
            mono = mono[: int(self.limit_s * SR)]
        # trailing silence lets the VAD close the last sentence
        return np.concatenate([mono, np.zeros(int(self.tail_silence_s * SR), np.float32)]).astype(np.float32)

    async def stream(self) -> AsyncIterator[AudioChunk]:
        audio = await asyncio.to_thread(self._load)
        step = int(self.chunk_s * SR)
        loop = asyncio.get_running_loop()
        t0, w0 = loop.time(), now()
        for i, start in enumerate(range(0, len(audio), step)):
            if self.realtime:
                await asyncio.sleep(max(0.0, t0 + i * self.chunk_s - loop.time()))
            # stamped with when this audio "played", even if a busy consumer reads it later
            yield AudioChunk(audio[start : start + step], SR, t_captured=w0 + i * self.chunk_s)
