"""Silero VAD through pysilero-vad (bundled ggml runtime, no PyTorch)."""

from __future__ import annotations

import numpy as np

from livetrans.domain.ports import FloatArray


class SileroVad:
    def __init__(self) -> None:
        from pysilero_vad import SileroVoiceActivityDetector

        self._detector = SileroVoiceActivityDetector()
        self.frame_samples = int(self._detector.chunk_samples())

    def speech_probability(self, frame: FloatArray) -> float:
        pcm16 = (np.clip(frame, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        return float(self._detector.process_chunk(pcm16))
