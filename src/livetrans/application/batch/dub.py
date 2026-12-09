"""Voice-over track: synthesize each translated line, fit it into its time slot, lay it on a
timeline as long as the video. Mixing under the original audio is done by media.mix_voice_over."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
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
    out_path: Path,
    *,
    max_speed: float = 1.35,
    gap_s: float = 0.08,
    subtype: str = "PCM_16",
    on_line: Callable[[int, int], None] | None = None,
) -> DubStats:
    """Write the voice-over to `out_path` (WAV) line by line.

    Lines never overlap (each starts after the previous one ends), so the track is streamed to disk
    instead of held in memory: at 48 kHz a 2-hour film is 1.4 GB of float32, twice that while growing.
    A line louder than full scale is turned down on its own.
    """
    import soundfile as sf

    sr = synth.sample_rate
    end = int((duration_s + 0.5) * sr)
    stats = DubStats()
    cursor = 0.0
    written = 0
    with sf.SoundFile(out_path, "w", samplerate=sr, channels=1, subtype=subtype) as f:

        def silence_until(sample: int) -> None:
            nonlocal written
            while written < min(sample, end):
                n = min(sample, end) - written
                n = min(n, sr * 10)
                f.write(np.zeros(n, np.float32))
                written += n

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
            peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
            if peak > 0.99:
                audio = audio * (0.99 / peak)
            start = max(c.start, cursor)  # never talk over our own previous line
            a = max(int(start * sr), written)
            silence_until(a)
            room = end - written
            if room > 0:
                f.write(audio[:room])
                written += min(len(audio), room)
            cursor = start + length + gap_s
            stats.overflow_s += max(0.0, start + length - next_start)
            stats.lines += 1
            if on_line:
                on_line(i + 1, len(cues))
        silence_until(end)
    return stats
