"""Batch speech recognition: speech found first, cues timed for reading."""

import numpy as np
import pytest

from livetrans.domain.progress import RateMeter, format_duration
from livetrans.domain.speech_timing import (
    TimingRules,
    Word,
    finish_timing,
    group_regions,
    speech_regions,
    words_to_cues,
)

FRAME = 0.032


def probs(*spans: tuple[float, float, float], total: float = 10.0) -> list[float]:
    """Speech probability per frame: `spans` are (start s, end s, probability)."""
    out = [0.05] * round(total / FRAME)
    for a, b, p in spans:
        for i in range(round(a / FRAME), round(b / FRAME)):
            out[i] = p
    return out


def test_regions_keep_a_short_shout_and_a_quiet_line_but_not_a_click():
    regions = speech_regions(probs((1.0, 1.3, 0.9), (3.0, 5.0, 0.4), (7.0, 7.05, 0.9)), FRAME)
    assert len(regions) == 2  # "No!" (0.3 s) and a quiet line at probability 0.4; the 50 ms click is gone
    assert regions[0][0] == pytest.approx(0.85, abs=0.05) and regions[0][1] == pytest.approx(1.45, abs=0.05)


def test_regions_bridge_a_short_dip_inside_a_line():
    regions = speech_regions(probs((1.0, 2.0, 0.9), (2.0, 2.15, 0.1), (2.15, 3.0, 0.9)), FRAME)
    assert len(regions) == 1


def test_chunks_join_nearby_speech_and_split_long_stretches():
    assert group_regions([(0.0, 2.0), (2.5, 4.0), (9.0, 10.0)]) == [(0.0, 4.0), (9.0, 10.0)]
    long = group_regions([(0.0, 60.0)], max_chunk_s=25)
    assert [round(b - a) for a, b in long] == [25, 25, 10]


def w(start: float, end: float, text: str) -> Word:
    return Word(start, end, text)


def test_cues_split_at_pauses_and_sentence_ends():
    words = [w(0.0, 0.4, " Run!"), w(0.8, 1.2, " Get"), w(1.2, 1.5, " down!"), w(3.0, 3.3, " Now.")]
    assert words_to_cues(words, "en") == [(0.0, 0.4, "Run!"), (0.8, 1.5, "Get down!"), (3.0, 3.3, "Now.")]


def test_cues_respect_two_subtitle_lines_for_chinese():
    words = [w(i * 0.2, i * 0.2 + 0.2, "字") for i in range(40)]
    cues = words_to_cues(words, "zh")
    assert all(len(c[2]) <= 32 for c in cues) and sum(len(c[2]) for c in cues) == 40


def test_timing_keeps_short_lines_readable_and_never_lingers_into_silence():
    rules = TimingRules()
    cues = finish_timing(
        [
            (10.0, 10.3, "No!"),
            (12.0, 13.0, "We have to go, right now, before they come back."),
            (200.0, 201.0, "Later."),
        ]
    )
    assert cues[0][1] - cues[0][0] >= rules.min_s  # a 0.3 s shout stays up long enough to read
    assert cues[1][1] <= 13.0 + rules.linger_s  # gone shortly after the speech, not minutes later
    assert cues[2][0] == 200.0


def test_timing_leaves_a_gap_and_chains_close_cues():
    cues = finish_timing([(0.0, 1.0, "One."), (1.3, 2.0, "Two."), (5.0, 6.0, "Three.")])
    assert cues[0][1] == pytest.approx(1.3 - TimingRules().gap_s)  # 0.3 s apart: chained, no flicker
    assert cues[1][1] < 5.0 - TimingRules().gap_s


def test_timing_caps_duration_at_seven_seconds():
    (cue,) = finish_timing([(0.0, 9.0, "x" * 200)])
    assert cue[1] - cue[0] <= 7.0


def test_rate_meter_skips_startup_and_waits_for_enough_samples():
    now = [0.0]
    meter = RateMeter(min_samples=3, clock=lambda: now[0])
    now[0] = 30.0  # first line done after a 30 s model start-up
    meter.update(1)
    assert meter.eta(99) is None
    for n in range(2, 6):
        now[0] += 2.0  # then 2 s per line
        meter.update(n)
    assert meter.eta(100) == pytest.approx(200.0)
    assert (
        format_duration(45) == "45 s"
        and format_duration(720) == "12 min"
        and format_duration(4500) == "1 h 15 min"
    )


class FakeVad:
    frame_samples = 512

    def speech_probability(self, frame: np.ndarray) -> float:
        return 0.9 if float(np.abs(frame).mean()) > 0.05 else 0.05


class FakeRecognizer:
    def __init__(self) -> None:
        self.heard: list[float] = []
        self.languages: list[str | None] = []

    def detect_language(self, audio: np.ndarray) -> dict[str, float]:
        return {"ja": 0.9, "ko": 0.95}  # Korean is not one of the app's languages: ignored

    def transcribe_words(self, audio, language, *, word_level=True):
        self.heard.append(len(audio) / 16000)
        self.languages.append(language)
        # one real word, and one "word" placed in the silence after the chunk's speech
        return [
            Word(0.25, 0.6, "行け"),
            Word(len(audio) / 16000 + 0.5, len(audio) / 16000 + 0.9, "幻"),
        ], language


def test_transcribe_film_hears_only_speech_in_one_language(tmp_path):
    import soundfile as sf

    from livetrans.application.batch.transcribe import transcribe_film

    sr = 16000
    audio = np.zeros(sr * 40, dtype=np.float32)
    for a in (2.0, 30.0):  # two shouts, 28 s of silence (music in a film) between them
        audio[int(a * sr) : int((a + 0.4) * sr)] = 0.3 * np.sin(np.arange(int(0.4 * sr)) / 3)
    path = tmp_path / "a.wav"
    sf.write(path, audio, sr)
    stt, seen = FakeRecognizer(), []
    cues, lang = transcribe_film(str(path), stt, FakeVad(), None, lambda *p: seen.append(p))
    assert lang == "ja" and set(stt.languages) == {"ja"}
    assert sum(stt.heard) < 3.0  # under 3 s of 40 s sent to the recognizer
    assert [c[2] for c in cues] == ["行け", "行け"]  # the word in the silence was dropped
    assert cues[0][0] == pytest.approx(2.0, abs=0.3) and cues[1][0] == pytest.approx(30.0, abs=0.3)
    assert seen[-1][0] == "recognize" and seen[-1][1] == pytest.approx(seen[-1][2])


def test_aligned_words_get_back_their_punctuation_and_spaces():
    from livetrans.adapters.stt.qwen import attach_text

    en = attach_text(
        "Run! Get down, now.",
        [
            {"text": "Run", "start_time": 0.0, "end_time": 0.3},
            {"text": "Get", "start_time": 0.6, "end_time": 0.8},
            {"text": "down", "start_time": 0.8, "end_time": 1.1},
            {"text": "now", "start_time": 1.3, "end_time": 1.5},
        ],
        offset=10.0,
    )
    assert "".join(w.text for w in en) == "Run! Get down, now."
    assert [w.text for w in en] == ["Run!", " Get", " down,", " now."]
    assert en[0].start == 10.0 and en[-1].end == 11.5

    zh = attach_text(
        "快跑！趴下。",
        [{"text": c, "start_time": i * 0.2, "end_time": i * 0.2 + 0.2} for i, c in enumerate("快跑趴下")],
    )
    assert [w.text for w in zh] == ["快", "跑！", "趴", "下。"]


def test_batch_uses_the_recognizer_mapped_to_the_film_language(monkeypatch, tmp_path):
    from livetrans.adapters.stt import factory
    from livetrans.application.batch import engines as eng
    from livetrans.config.profiles import PROFILES, batch_recognizer

    mac = PROFILES["mac-m1"]
    assert batch_recognizer(mac, "zh") == batch_recognizer(mac, "en") == "qwen3-asr-0.6b"
    assert batch_recognizer(mac, "ja") == batch_recognizer(mac, "vi") == mac.batch_stt

    loaded, released = [], []

    class Fake:
        def __init__(self, name: str) -> None:
            self.name = name

        def transcribe_words(self, audio, language, *, word_level=True):
            return [], language

        def detect_language(self, audio):
            return {}

        def release(self) -> None:
            released.append(self.name)

    monkeypatch.setattr(factory, "load", lambda c, path, **kw: loaded.append(c.name) or Fake(c.name))
    monkeypatch.setattr(eng, "resolve", lambda c, allow: c.repo)
    monkeypatch.setattr(eng, "cached_repos", set)
    monkeypatch.setattr(eng, "is_on_disk", lambda c, cached=None: c.name == "qwen3-asr-0.6b")
    with eng.Engines(mac, False, tmp_path) as engines:
        detector = engines.transcriber()  # only Qwen is on disk: it detects the language
        assert detector.name == "qwen3-asr-0.6b"
        assert engines.transcriber("zh") is detector  # same model: no reload
        assert engines.transcriber("ja").name == mac.batch_stt  # Japanese: switch, releasing Qwen
    assert loaded == ["qwen3-asr-0.6b", mac.batch_stt] and released[0] == "qwen3-asr-0.6b"
