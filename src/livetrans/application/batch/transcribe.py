"""Batch speech recognition: find the speech first, then recognize only the speech.

Whisper run over a whole film decodes 30-second windows of everything, music and explosions included: it
invents lines over music (which then stay on screen for the whole window), skips short or quiet lines next
to loud effects, and gives segment times that snap to its window grid. Here a voice-activity detector marks
where people speak, each chunk of speech is recognized on its own (level-normalized, so quiet lines are
heard), and cue times come from the recognized words. The audio is read in blocks, never whole.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

import numpy as np

from livetrans.domain.ports import FloatArray, TimedText, WordRecognizer
from livetrans.domain.speech_timing import Region, Word, group_regions, speech_regions, words_to_cues

SR = 16_000
BLOCK_S = 60.0
CHUNK_PAD_S = 0.2  # audio kept around each chunk so word edges are not clipped
TARGET_RMS = 0.1  # about -20 dBFS: quiet dialogue is raised to normal level before recognition
MAX_GAIN = 8.0
DETECT_S = 30.0  # speech used to decide the film's language

Progress = Callable[[str, float, float], None]  # (phase, done, total) in seconds of audio


class FrameVad(Protocol):
    frame_samples: int

    def speech_probability(self, frame: FloatArray) -> float: ...


def _read(path: str, start_s: float, stop_s: float) -> FloatArray:
    import soundfile as sf

    with sf.SoundFile(path) as f:
        sr = f.samplerate
        f.seek(min(int(start_s * sr), f.frames))
        audio = f.read(max(0, int((stop_s - start_s) * sr)), dtype="float32", always_2d=True).mean(axis=1)
    if sr != SR:
        import soxr

        audio = soxr.resample(audio, sr, SR)
    return np.ascontiguousarray(audio, dtype=np.float32)


def _duration(path: str) -> float:
    import soundfile as sf

    return float(sf.info(path).duration)


def detect_speech(path: str, vad: FrameVad, progress: Progress | None = None) -> list[Region]:
    total = _duration(path)
    n = vad.frame_samples
    probs: list[float] = []
    t = 0.0
    while t < total:
        block = _read(path, t, min(total, t + BLOCK_S))
        usable = len(block) - len(block) % n
        probs += [vad.speech_probability(block[i : i + n]) for i in range(0, usable, n)]
        t += usable / SR if usable else BLOCK_S
        if progress:
            progress("detect", min(t, total), total)
    return speech_regions(probs, n / SR)


def _level(audio: FloatArray) -> FloatArray:
    rms = float(np.sqrt(np.mean(audio**2))) if len(audio) else 0.0
    if rms <= 1e-5:
        return audio
    gain = min(MAX_GAIN, TARGET_RMS / rms)
    return np.clip(audio * gain, -1.0, 1.0).astype(np.float32)


def _decide_language(path: str, chunks: list[Region], stt: WordRecognizer, allowed: set[str]) -> str | None:
    """Decided once for the whole film from its first ~30 s of speech (probabilities weighted by chunk
    length), so a short shout cannot switch the language of one line; only the app's languages count."""
    votes: dict[str, float] = {}
    heard = 0.0
    for a, b in chunks:
        probs = stt.detect_language(_level(_read(path, a, min(b, a + 30.0))))
        for lang, p in probs.items():
            if lang in allowed:
                votes[lang] = votes.get(lang, 0.0) + p * (b - a)
        heard += b - a
        if heard >= DETECT_S:
            break
    return max(votes, key=lambda k: votes[k]) if votes else None


def transcribe_film(
    path: str,
    stt: WordRecognizer,
    vad: FrameVad,
    language: str | None,
    progress: Progress | None = None,
    *,
    languages: set[str] | None = None,
    word_level: bool = True,
) -> tuple[list[TimedText], str | None]:
    """Speech-timed cues (start of the first word, end of the last) and the film's language."""
    regions = detect_speech(path, vad, progress)
    chunks = group_regions(regions)
    if not chunks:
        return [], language
    language = language or _decide_language(path, chunks, stt, languages or {"vi", "en", "ja", "zh"})
    total = sum(b - a for a, b in chunks)
    done = 0.0
    cues: list[TimedText] = []
    for a, b in chunks:
        start = max(0.0, a - CHUNK_PAD_S)
        words, _ = stt.transcribe_words(
            _level(_read(path, start, b + CHUNK_PAD_S)), language, word_level=word_level
        )
        inside = [r for r in regions if r[1] > a and r[0] < b]
        by_region: dict[Region, list[Word]] = {}
        for w in words:
            placed = _place(Word(start + w.start, start + w.end, w.text), inside)
            if placed:
                by_region.setdefault(placed[0], []).append(placed[1])
        for region in sorted(by_region):  # a pause the detector heard always ends a cue
            cues += words_to_cues(by_region[region], language or "")
        done += b - a
        if progress:
            progress("recognize", done, total)
    return cues, language


def _place(w: Word, regions: list[Region]) -> tuple[Region, Word] | None:
    """The detected speech region a word belongs to, with the word kept inside it: Whisper's word times can
    drift into the silence around a line, which would make the subtitle appear early or linger."""
    if not regions:
        return None
    best = max(regions, key=lambda r: min(w.end, r[1]) - max(w.start, r[0]))
    start, end = max(w.start, best[0]), min(w.end, best[1])
    if end <= start:  # entirely outside any speech: a hallucinated word
        return None
    return best, Word(start, end, w.text)
