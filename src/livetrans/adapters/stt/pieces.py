"""Batch speech recognition over a long file, one piece at a time.

Whisper (mlx-whisper and faster-whisper alike) reads the whole file and computes the spectrogram of all
of it before decoding: for a 2-hour film that is ~460 MB of 16 kHz audio plus ~370 MB of mel features.
Reading ~10-minute pieces from disk keeps that at ~70 MB. Each cut is placed in the middle of the longest
pause near the piece's end, so no line of dialogue is split.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from livetrans.domain.ports import FloatArray, TimedText

SR = 16_000
PIECE_S = 600.0  # target piece length
SEARCH_S = 60.0  # look this far back from the target for a quiet place to cut
_FRAME_S = 0.1
_QUIET_S = 0.5

SegmentsFn = Callable[[FloatArray, str | None], tuple[list[TimedText], str | None]]


def _read(path: str, start: int, stop: int) -> FloatArray:
    import soundfile as sf

    with sf.SoundFile(path) as f:
        sr = f.samplerate
        f.seek(int(start * sr / SR))
        audio = f.read(int((stop - start) * sr / SR), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    if sr != SR:
        import soxr

        mono = soxr.resample(mono, sr, SR)
    return np.ascontiguousarray(mono, dtype=np.float32)


def quietest_point(audio: FloatArray) -> int:
    """Sample index in the middle of the longest quiet stretch of `audio`.

    The middle, not the quietest instant: a cut right before a line made Whisper mishear its first word
    ("Tom, there she is" -> "Done. There she is") and invent words in a long silent tail.
    """
    frame = int(_FRAME_S * SR)
    n = len(audio) // frame
    if n == 0:
        return len(audio)
    rms = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1))
    k = min(n, max(1, int(_QUIET_S / _FRAME_S)))
    smooth = np.convolve(rms, np.ones(k) / k, mode="same")
    floor, typical = float(smooth.min()), float(np.median(smooth))
    quiet = smooth <= floor + 0.1 * (typical - floor)
    best_len, best_mid, run = 0, int(np.argmin(smooth)), 0
    for idx, q in enumerate(quiet):
        run = run + 1 if q else 0
        if run > best_len:
            best_len, best_mid = run, idx - run // 2
    return best_mid * frame + frame // 2


def cut_points(path: str, piece_s: float = PIECE_S, search_s: float = SEARCH_S) -> list[int]:
    """Sample offsets where pieces start (first is 0); the last piece runs to the end."""
    import soundfile as sf

    info = sf.info(path)
    total = int(info.duration * SR)
    piece, search = int(piece_s * SR), int(search_s * SR)
    cuts, start = [0], 0
    while total - start > piece + search:  # a short tail is folded into the last piece
        lo = start + piece - search
        cut = lo + quietest_point(_read(path, lo, start + piece))
        cuts.append(cut)
        start = cut
    return cuts


def transcribe_in_pieces(
    path: str,
    segments: SegmentsFn,
    language: str | None,
    *,
    piece_s: float = PIECE_S,
    search_s: float = SEARCH_S,
) -> tuple[list[TimedText], str | None]:
    """Run `segments(audio, language)` on each piece; times are shifted back to the whole file. The
    language found in the first piece with speech is kept for the rest (no flip-flopping)."""
    import soundfile as sf

    total = int(sf.info(path).duration * SR)
    cuts = cut_points(path, piece_s, search_s)
    out: list[TimedText] = []
    detected = language
    for start, stop in zip(cuts, [*cuts[1:], total], strict=True):
        segs, lang = segments(_read(path, start, stop), detected)
        if detected is None and segs:
            detected = lang
        offset, length = start / SR, (stop - start) / SR
        out += [(offset + a, offset + min(b, length), t) for a, b, t in segs]
    return out, detected
