"""Vietnamese voice-over with VieNeu-TTS v3 Turbo (`vieneu` SDK; usage from its model card)."""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from livetrans.domain.ports import FloatArray


class VieneuSynth:
    def __init__(self, precision: str | None = None, voice: str | None = None) -> None:
        import onnxruntime
        from vieneu import Vieneu

        onnxruntime.set_default_logger_severity(3)  # errors only: its warnings are not actionable for users
        # precision="int8" is ~2x faster on CPU but needs VNNI (not on 7th-gen Intel next to a 940MX).
        self.tts: Any = Vieneu(precision=precision) if precision else Vieneu()
        self.voice = voice
        self.sample_rate = int(getattr(self.tts, "sample_rate", 48_000))

    def release(self) -> None:
        """Drop the TTS models (llama.cpp backbone + ONNX decoder) so the memory can be reused."""
        close = getattr(self.tts, "close", None)
        if callable(close):
            close()
        self.tts = None

    def synthesize(self, text: str) -> tuple[FloatArray, float | None]:
        kwargs = {"voice": self.voice} if self.voice else {}
        stream = getattr(self.tts, "infer_stream", None)
        if stream is None:
            audio = np.asarray(self.tts.infer(text, **kwargs), dtype=np.float32).reshape(-1)
            return audio, None
        t0 = time.perf_counter()
        first: float | None = None
        chunks = []
        for chunk in stream(text, **kwargs):
            if first is None:
                first = time.perf_counter() - t0
            chunks.append(np.asarray(chunk, dtype=np.float32).reshape(-1))
        return (np.concatenate(chunks) if chunks else np.zeros(0, np.float32)), first
