"""From speech-probability frames and word timestamps to readable, precisely timed subtitle cues.

1. `speech_regions`: where people speak, from a voice-activity detector, tuned to keep short shouts and quiet
   lines (low onset threshold, hysteresis, short minimum length).
2. `group_regions`: regions packed into chunks of at most ~25 s for the recognizer, which then never hears
   long stretches of music (where Whisper invents text) and hears each short line on its own.
3. `words_to_cues`: recognized words split into cues at pauses, sentence ends and length limits.
4. `finish_timing`: final on-screen times: a cue appears with the speech, stays long enough to be read,
   never stays more than a moment after the speech ends, never exceeds 7 s, and leaves a short gap before
   the next cue.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

Region = tuple[float, float]


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str  # as the recognizer wrote it, with its leading space for space-separated languages


@dataclass(frozen=True)
class RegionSettings:
    onset: float = 0.35  # speech starts when the probability reaches this
    offset: float = 0.2  # ...and ends after it stays below this for min_silence_s
    min_silence_s: float = 0.3
    min_speech_s: float = 0.1  # "No!" is about 0.3 s; keep anything plausible
    pad_s: float = 0.15


def speech_regions(
    probs: Sequence[float], frame_s: float, s: RegionSettings = RegionSettings()
) -> list[Region]:
    regions: list[Region] = []
    start: int | None = None
    quiet = 0
    for i, p in enumerate(probs):
        if start is None:
            if p >= s.onset:
                start, quiet = i, 0
            continue
        quiet = quiet + 1 if p < s.offset else 0
        if quiet * frame_s >= s.min_silence_s:
            regions.append((start * frame_s, (i - quiet + 1) * frame_s))
            start = None
    if start is not None:
        regions.append((start * frame_s, len(probs) * frame_s))
    total = len(probs) * frame_s
    padded = [(max(0.0, a - s.pad_s), min(total, b + s.pad_s)) for a, b in regions if b - a >= s.min_speech_s]
    merged: list[Region] = []
    for a, b in padded:  # padding can make neighbours touch
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def group_regions(
    regions: Sequence[Region], *, max_chunk_s: float = 25.0, max_gap_s: float = 1.0
) -> list[Region]:
    """Chunks for the recognizer: nearby regions together (context helps), long ones split."""
    chunks: list[Region] = []
    for start, b in regions:
        a = start
        while b - a > max_chunk_s:  # continuous speech (or speech-like music): fixed slices
            chunks.append((a, a + max_chunk_s))
            a += max_chunk_s
        if chunks and a - chunks[-1][1] <= max_gap_s and b - chunks[-1][0] <= max_chunk_s:
            chunks[-1] = (chunks[-1][0], b)
        else:
            chunks.append((a, b))
    return chunks


CJK = {"ja", "zh"}
SENTENCE_END = tuple(".?!…。？！")


def max_chars(lang: str) -> int:
    """Two subtitle lines: 42 characters each for Latin scripts, 16 for Japanese / Chinese."""
    return 32 if lang in CJK else 84


def _sentence_break(current: Sequence[Word], nxt: Word, lang: str) -> bool:
    """A finished sentence ends the cue when a short breath follows it, or when the cue already holds a
    real line of speech: a reply that cuts in (no pause at all) then gets its own cue instead of being
    shown, and translated, as the end of the other speaker's line. Quick shouts ("Go! Go!") stay
    together so they do not flash by one word at a time."""
    if not current[-1].text.strip().endswith(SENTENCE_END):
        return False
    chars = len("".join(w.text for w in current).strip())
    return (
        nxt.start - current[-1].end >= 0.15
        or current[-1].end - current[0].start >= 1.0
        or chars >= max_chars(lang) // 5
    )


def words_to_cues(
    words: Sequence[Word], lang: str, *, pause_s: float = 0.45, max_s: float = 7.0
) -> list[tuple[float, float, str]]:
    cues: list[tuple[float, float, str]] = []
    current: list[Word] = []
    limit = max_chars(lang)

    def flush() -> None:
        text = "".join(w.text for w in current).strip()
        if text:
            cues.append((current[0].start, current[-1].end, text))
        current.clear()

    for w in words:
        if current:
            joined = len("".join(x.text for x in current).strip()) + len(w.text)
            if (
                w.start - current[-1].end >= pause_s
                or w.end - current[0].start > max_s
                or joined > limit
                or _sentence_break(current, w, lang)
            ):
                flush()
        current.append(w)
    if current:
        flush()
    return cues


@dataclass(frozen=True)
class TimingRules:
    min_s: float = 5 / 6  # shortest time a cue stays up
    max_s: float = 7.0
    chars_per_s: float = 17.0  # reading speed the cue duration should allow
    linger_s: float = 0.6  # longest a cue may stay after its speech ends (to finish reading)
    gap_s: float = 0.084  # two frames at 24 fps between consecutive cues
    snap_s: float = 0.5  # cues closer than this are chained (gap closed to gap_s) to avoid flicker


def finish_timing(
    cues: Sequence[tuple[float, float, str]], rules: TimingRules = TimingRules()
) -> list[tuple[float, float, str]]:
    """`cues` are speech-timed (start / end of the words) with the text that will be shown."""
    out: list[tuple[float, float, str]] = []
    for i, (start, end, text) in enumerate(cues):
        reading = max(rules.min_s, len(text) / rules.chars_per_s)
        want = max(end, start + reading)
        want = min(want, end + rules.linger_s, start + rules.max_s)
        want = max(want, start + rules.min_s)  # very short shouts still stay readable
        if i + 1 < len(cues):
            nxt = cues[i + 1][0]
            if nxt - want < rules.snap_s:
                want = nxt - rules.gap_s
            want = min(want, nxt - rules.gap_s, start + rules.max_s)
        out.append((start, max(want, start + 0.2), text))
    return out
