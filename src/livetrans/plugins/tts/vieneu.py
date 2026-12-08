"""Vietnamese voice-over with VieNeu-TTS v3 Turbo (`pip install vieneu`; usage from its model card)."""

from __future__ import annotations

import time

import numpy as np


class VieneuSynth:
    def __init__(self, precision: str | None = None, voice: str | None = None) -> None:
        from vieneu import Vieneu

        # precision="int8" is ~2x faster on CPU but needs VNNI (not on 7th-gen Intel next to a 940MX).
        self.tts = Vieneu(precision=precision) if precision else Vieneu()
        self.voice = voice
        self.sample_rate = int(getattr(self.tts, "sample_rate", 48_000))

    def synthesize(self, text: str) -> tuple[np.ndarray, float | None]:
        """Return (audio, seconds to first audio chunk or None if streaming is unavailable)."""
        kwargs = {"voice": self.voice} if self.voice else {}
        stream = getattr(self.tts, "infer_stream", None)
        if stream is not None:
            t0 = time.perf_counter()
            first: float | None = None
            chunks = []
            for chunk in stream(text, **kwargs):
                if first is None:
                    first = time.perf_counter() - t0
                chunks.append(np.asarray(chunk, dtype=np.float32).reshape(-1))
            return (np.concatenate(chunks) if chunks else np.zeros(0, np.float32)), first
        return np.asarray(self.tts.infer(text, **kwargs), dtype=np.float32).reshape(-1), None
