"""Voice-over track: synthesize each translated line, fit it into its time slot, lay it on a
timeline as long as the video. Mixing under the original audio is done by media.mix_voice_over."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from livetrans.adapters.media.subtitles import Cue


class Synth(Protocol):
    sample_rate: int

    def synthesize(self, text: str) -> tuple[np.ndarray, float | None]: ...


Stretch = Callable[[np.ndarray, int, float], np.ndarray]


@dataclass
class DubStats:
    lines: int = 0
    sped_up: int = 0  # lines played faster to fit their slot
    overflow_s: float = 0.0  # total time lines still ran past the next line's start
    max_speed: float = 1.0


def build_dub(
    cues: Sequence[Cue],
    synth: Synth,
    duration_s: float,
    stretch: Stretch,
    *,
    max_speed: float = 1.35,
    gap_s: float = 0.08,
    on_line: Callable[[int, int], None] | None = None,
) -> tuple[np.ndarray, DubStats]:
    sr = synth.sample_rate
    track = np.zeros(int((duration_s + 2) * sr), dtype=np.float32)
    stats = DubStats()
    cursor = 0.0
    for i, c in enumerate(cues):
        text = (c.translation or "").strip()
        if not text:
            continue
        audio, _ = synth.synthesize(text)
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        nxt = next((n for n in cues[i + 1 :] if (n.translation or "").strip()), None)
        next_start = nxt.start if nxt else duration_s  # silent cues do not shorten the slot
        slot = max(0.3, max(c.end, next_start) - c.start - gap_s)  # may use the silence after the line
        length = len(audio) / sr
        if length > slot:
            factor = min(max_speed, length / slot)
            audio = stretch(audio, sr, factor)
            stats.sped_up += 1
            stats.max_speed = max(stats.max_speed, factor)
            length = len(audio) / sr
        start = max(c.start, cursor)  # never talk over our own previous line
        a = int(start * sr)
        if a + len(audio) > len(track):
            track = np.concatenate([track, np.zeros(a + len(audio) - len(track), np.float32)])
        track[a : a + len(audio)] += audio
        cursor = start + length + gap_s
        stats.overflow_s += max(0.0, start + length - next_start)
        stats.lines += 1
        if on_line:
            on_line(i + 1, len(cues))
    peak = float(np.max(np.abs(track))) if len(track) else 0.0
    if peak > 0.99:
        track /= peak / 0.99
    return track[: int((duration_s + 0.5) * sr)], stats
