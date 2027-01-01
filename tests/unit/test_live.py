import asyncio

import numpy as np
import pytest

from livetrans.application.live.echo import EchoGate
from livetrans.application.live.screen_source import ScreenSubtitleSource
from livetrans.application.live.segmenter import VadSegmenter
from livetrans.application.live.speech import VoiceOverSink
from livetrans.domain.types import AudioChunk, Lang, Segment

FRAME = 512


class EnergyVad:
    """Speech = loud frame. Stands in for Silero in tests."""

    frame_samples = FRAME

    def speech_probability(self, frame):
        return 1.0 if float(np.abs(frame).mean()) > 0.1 else 0.0


class EchoStt:
    def __init__(self):
        self.lengths = []

    def transcribe_array(self, audio, language):
        self.lengths.append(len(audio))
        return f" utterance {len(self.lengths)} ", "en"


def tone(seconds, loud):
    return np.full(int(16_000 * seconds), 0.5 if loud else 0.0, np.float32)


async def chunks(*parts):
    for p in parts:
        for i in range(0, len(p), 1600):  # 100 ms chunks like the capture adapters
            yield AudioChunk(p[i : i + 1600], 16_000)
            await asyncio.sleep(0)


async def test_segmenter_cuts_on_silence_and_drops_blips():
    stt = EchoStt()
    seg = VadSegmenter(EnergyVad(), stt, min_silence_s=0.4, min_speech_s=0.3)
    audio = chunks(
        tone(1.0, True),
        tone(0.6, False),
        tone(0.1, True),
        tone(0.6, False),
        tone(0.8, True),
        tone(0.6, False),
    )
    out = [s async for s in seg.transcribe(audio)]
    assert [s.text for s in out] == ["utterance 1", "utterance 2"]  # the 0.1 s blip is ignored
    assert all(s.src_lang is Lang.EN and s.duration_s > 0.8 for s in out)


async def test_segmenter_forces_a_cut_on_long_monologue():
    stt = EchoStt()
    seg = VadSegmenter(EnergyVad(), stt, max_utterance_s=2.0)
    out = [s async for s in seg.transcribe(chunks(tone(5.0, True), tone(0.6, False)))]
    assert len(out) >= 2 and max(stt.lengths) <= 2.5 * 16_000


async def test_segmenter_ignores_audio_while_echo_gate_is_open():
    gate = EchoGate(tail_s=0)
    gate.hold(60)
    stt = EchoStt()
    seg = VadSegmenter(EnergyVad(), stt, gate=gate)
    assert [s async for s in seg.transcribe(chunks(tone(1.0, True), tone(0.6, False)))] == []


class Frames:
    def __init__(self, frames):
        self.frames = frames
        self.i = 0

    def __call__(self):
        f = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return f


def img(value):
    a = np.zeros((40, 200, 3), np.uint8)
    a[10:30, 20 : 60 + value] = 255  # different "text" widths
    return a


class CountingOcr:
    def __init__(self, texts):
        self.texts = texts
        self.calls = 0

    def read(self, image):
        self.calls += 1
        return self.texts[int(image[20, 100, 0] > 0)]


async def test_screen_source_reads_each_new_stable_subtitle_once():
    frames = [img(0)] * 4 + [img(100)] * 4
    ocr = CountingOcr(["Hello.", "Goodbye."])
    src = ScreenSubtitleSource(Frames(frames), ocr, lang=Lang.EN, fps=200, stable_frames=2)
    out = []
    async for s in src.stream():
        out.append(s)
        if len(out) == 2:
            src.stop()
    assert [s.text for s in out] == ["Hello.", "Goodbye."] and ocr.calls == 2


class Synth:
    sample_rate = 100

    def synthesize(self, text):
        return np.zeros(10, np.float32), None


async def test_voice_over_drops_stale_lines_and_opens_the_gate():
    played = []
    gate = EchoGate(tail_s=0)

    def play(audio, sr):
        played.append(gate.active)

    sink = VoiceOverSink(Synth(), play, gate=gate, max_backlog=1)
    for i in range(4):
        await sink.speak(Segment(i, "x", translation=f"line {i}"))
    await sink.drain()
    assert played and all(played)  # capture was gated while speaking
    assert sink.dropped >= 1


@pytest.mark.parametrize("text", ["", "   "])
async def test_voice_over_skips_empty(text):
    sink = VoiceOverSink(Synth(), lambda a, sr: pytest.fail("should not play"))
    await sink.speak(Segment(0, "x", translation=text))
    await sink.drain()


async def test_the_last_line_is_kept_when_the_source_ends_mid_speech():
    seg = VadSegmenter(EnergyVad(), EchoStt(), min_silence_s=0.4, min_speech_s=0.3)
    audio = chunks(tone(1.0, True), tone(0.6, False), tone(1.0, True))
    assert [s.text async for s in seg.transcribe(audio)] == ["utterance 1", "utterance 2"]
    blip = chunks(tone(0.1, True))
    assert [s async for s in seg.transcribe(blip)] == []
