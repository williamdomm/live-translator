"""On-screen subtitles as a TextSource: capture a region a few times per second, wait until the image is
stable (subtitles fade in), OCR it only when it changed (perceptual hash via ImageHash)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from itertools import count

import numpy as np
import numpy.typing as npt

from livetrans.domain.ports import OcrEngine
from livetrans.domain.types import Lang, Segment, now

Grab = Callable[[], npt.NDArray[np.uint8]]


class ScreenSubtitleSource:
    def __init__(
        self,
        grab: Grab,
        ocr: OcrEngine,
        *,
        lang: Lang | None = None,
        fps: float = 8,
        stable_frames: int = 2,
        max_hash_distance: int = 4,
    ) -> None:
        self.grab, self.ocr, self.lang = grab, ocr, lang
        self.interval = 1 / fps
        self.stable_frames = stable_frames
        self.max_distance = max_hash_distance
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def stream(self) -> AsyncIterator[Segment]:
        import imagehash
        from PIL import Image

        ids = count()
        prev_hash = None
        stable = 0
        read_hash = None
        last_text = ""
        first_seen = now()
        while not self._stop.is_set():
            t = now()
            frame = await asyncio.to_thread(self.grab)
            h = imagehash.dhash(Image.fromarray(frame).convert("L"))
            if prev_hash is not None and h - prev_hash <= self.max_distance:
                stable += 1
            else:
                stable, first_seen = 0, t
            prev_hash = h
            if stable == self.stable_frames and (read_hash is None or h - read_hash > self.max_distance):
                read_hash = h
                text = " ".join((await asyncio.to_thread(self.ocr.read, frame)).split())
                if text and text != last_text:
                    seg = Segment(next(ids), text, src_lang=self.lang)
                    seg.marks["source"] = first_seen  # latency counted from when the line appeared
                    yield seg
                last_text = text
            await asyncio.sleep(max(0.0, self.interval - (now() - t)))
