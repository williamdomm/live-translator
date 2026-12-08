"""System audio on Windows via WASAPI loopback (SoundCard library).

Loopback taps the default output device, so it works with speakers, wired or Bluetooth headphones.
Our own voice-over is played on the same device; the live session gates capture while it speaks
(application.live.echo.EchoGate) instead of excluding the process at the OS level.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator

import numpy as np

from livetrans.domain.types import AudioChunk

TARGET_SR = 16_000


class SoundcardLoopback:
    def __init__(self, capture_sr: int = 48_000, block_s: float = 0.1) -> None:
        self.capture_sr = capture_sr
        self.block = int(capture_sr * block_s)
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    async def stream(self) -> AsyncIterator[AudioChunk]:
        import soundcard as sc
        import soxr

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[AudioChunk | None] = asyncio.Queue(maxsize=200)

        def worker() -> None:
            speaker = sc.default_speaker()
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            resampler = soxr.ResampleStream(self.capture_sr, TARGET_SR, 1, dtype="float32")
            try:
                with mic.recorder(samplerate=self.capture_sr, channels=2, blocksize=self.block) as rec:
                    while not self._stop.is_set():
                        data = rec.record(numframes=self.block)
                        mono = np.asarray(data, dtype=np.float32).mean(axis=1)
                        out = resampler.resample_chunk(mono)
                        if len(out):
                            loop.call_soon_threadsafe(queue.put_nowait, AudioChunk(out, TARGET_SR))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        thread = threading.Thread(target=worker, name="loopback-capture", daemon=True)
        thread.start()
        while (chunk := await queue.get()) is not None:
            yield chunk
