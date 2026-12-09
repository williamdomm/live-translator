"""Long-file speech recognition in pieces: cuts at quiet places, times map back, nothing lost."""

import numpy as np
import pytest

sf = pytest.importorskip("soundfile")

from livetrans.adapters.stt import pieces  # noqa: E402

SR = pieces.SR


def _tone(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_quietest_point_is_the_middle_of_the_longest_pause():
    short_gap, long_gap = np.zeros(SR // 2, np.float32), np.zeros(3 * SR, np.float32)
    audio = np.concatenate([_tone(2), short_gap, _tone(2), long_gap, _tone(2)])
    cut = pieces.quietest_point(audio)
    assert abs(cut - 6 * SR) <= 0.3 * SR  # long pause spans 4.5-7.5 s


def test_pieces_cut_in_silence_and_times_map_back(tmp_path):
    # "speech" (tone) with a 1 s silence at 8.5-9.5 s and at 17-18 s; pieces of ~10 s searched over 3 s
    audio = np.concatenate(
        [_tone(8.5), np.zeros(SR, np.float32), _tone(7.5), np.zeros(SR, np.float32), _tone(6)]
    )
    path = tmp_path / "a.wav"
    sf.write(path, audio, SR, subtype="FLOAT")

    cuts = pieces.cut_points(str(path), piece_s=10, search_s=3)
    assert len(cuts) == 3
    assert 8.5 * SR <= cuts[1] <= 9.5 * SR and 17 * SR <= cuts[2] <= 18 * SR

    seen = []

    def fake_segments(chunk, language):
        seen.append((len(chunk), language))
        # one "line" covering the speech at the start of each piece, a language only on the first
        return [(0.5, 1.5, f"line {len(seen)}")], ("en" if len(seen) == 1 else "fr")

    segs, lang = pieces.transcribe_in_pieces(str(path), fake_segments, None, piece_s=10, search_s=3)
    assert lang == "en" and [language for _, language in seen] == [None, "en", "en"]
    assert sum(n for n, _ in seen) == len(audio)  # every sample read exactly once
    starts = [a for a, _, _ in segs]
    assert starts == pytest.approx([0.5, cuts[1] / SR + 0.5, cuts[2] / SR + 0.5])


def test_short_file_is_one_piece(tmp_path):
    path = tmp_path / "short.wav"
    sf.write(path, _tone(12), SR)
    assert pieces.cut_points(str(path), piece_s=10, search_s=3) == [0]
