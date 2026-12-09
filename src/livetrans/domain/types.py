"""Data passed between pipeline stages."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum


class Lang(StrEnum):
    VI = "vi"
    EN = "en"
    JA = "ja"
    ZH = "zh"


class Style(StrEnum):
    """Register of the translation."""

    NATURAL = "natural"  # natural spoken language, the model's own judgement
    UNCENSORED = "uncensored"  # keep tone and emotion; profanity and slang stay as strong as the original
    CLEAN = "clean"  # family-friendly: meaning and emotion kept, profanity toned down


def now() -> float:
    """Monotonic clock used for every latency timestamp."""
    return time.perf_counter()


@dataclass
class AudioChunk:
    """PCM float32 mono, 16 kHz (resampled by the capture plugin)."""

    samples: object  # numpy.ndarray; kept untyped so core has no numpy dependency
    sample_rate: int
    t_captured: float = field(default_factory=now)


@dataclass
class Segment:
    """One line of dialogue moving through the pipeline.

    `marks` records when each stage finished, so end-to-end latency can be
    measured per line (see core.latency).
    """

    id: int
    text: str
    src_lang: Lang | None = None
    translation: str | None = None
    tgt_lang: Lang | None = None
    is_final: bool = True  # False = partial (streaming) update of the same id
    duration_s: float | None = None  # spoken/visible duration, used to fit TTS length
    speaker: str | None = None  # diarization label (STT) or None when unknown
    parts: tuple[int, ...] = ()  # ids of the fragments merged into this segment
    draft: bool = False  # a fast draft translation of a sentence still being spoken
    marks: dict[str, float] = field(default_factory=dict)

    def mark(self, stage: str) -> None:
        self.marks[stage] = now()
