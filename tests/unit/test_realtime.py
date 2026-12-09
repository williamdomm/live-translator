"""Lower-latency live behaviour: source preview, drafts while speaking, speculative decoding flags."""

import asyncio

import numpy as np
import pytest

from livetrans.application.live.pipeline import Pipeline, _mask_tail
from livetrans.application.live.segmenter import VadSegmenter
from livetrans.domain.types import AudioChunk, Lang, Segment


class Recorder:
    def __init__(self):
        self.events = []

    async def show(self, seg):
        kind = "final" if seg.is_final else ("preview" if seg.translation is None else "draft")
        self.events.append((kind, seg.id, seg.translation or seg.text))


class SlowTranslator:
    def __init__(self, delay=0.0, prefix="vi"):
        self.delay, self.prefix, self.calls = delay, prefix, 0

    async def translate(self, seg, target, ctx):
        self.calls += 1
        await asyncio.sleep(self.delay)
        yield f"[{self.prefix}] {seg.text}"


async def source(*segs, gap=0.0):
    for s in segs:
        await asyncio.sleep(gap)
        yield s


def seg(i, text, final):
    return Segment(i, text, src_lang=Lang.EN, is_final=final)


def test_mask_tail():
    assert _mask_tail("một hai ba bốn năm", 2) == "một hai ba …"
    assert _mask_tail("một hai", 2) == ""
    assert _mask_tail("một hai", 0) == "một hai"


async def test_preview_then_draft_then_final():
    rec = Recorder()
    draft = SlowTranslator(prefix="nháp")
    pipe = Pipeline(
        SlowTranslator(), Lang.VI, text_sinks=[rec], draft_translator=draft, stream_partial_mt=False
    )

    class Src:
        def stream(self):
            return source(
                seg(7, "I told you that I was", False),
                seg(7, "I told you that I was at work.", True),
                gap=0.05,
            )

    await pipe.run_subtitles(Src())
    kinds = [k for k, _, _ in rec.events]
    assert kinds[0] == "preview"  # the original shows before any translation
    assert "draft" in kinds and kinds[-1] == "final"
    assert all(i == 7 for _, i, _ in rec.events)
    assert rec.events[-1][2] == "[vi] I told you that I was at work."


async def test_final_line_cancels_a_slow_draft():
    rec = Recorder()
    pipe = Pipeline(
        SlowTranslator(),
        Lang.VI,
        text_sinks=[rec],
        draft_translator=SlowTranslator(delay=0.5),
        stream_partial_mt=False,
    )

    class Src:
        def stream(self):
            return source(seg(1, "Hello there my", False), seg(1, "Hello there my friend.", True))

    await pipe.run_subtitles(Src())
    assert "draft" not in [k for k, _, _ in rec.events]  # never shown after (or instead of) the final


class EnergyVad:
    frame_samples = 512

    def speech_probability(self, frame):
        return 1.0 if float(np.abs(frame).mean()) > 0.1 else 0.0


class CountingStt:
    def __init__(self):
        self.calls = []

    def transcribe_array(self, audio, language):
        self.calls.append(len(audio) / 16_000)
        return f"words {len(self.calls)}", "en"


async def chunks(*parts):
    for p in parts:
        for i in range(0, len(p), 1600):
            yield AudioChunk(p[i : i + 1600], 16_000)
            await asyncio.sleep(0)


def tone(seconds, loud):
    return np.full(int(16_000 * seconds), 0.5 if loud else 0.0, np.float32)


async def test_segmenter_emits_partials_with_the_final_lines_id():
    stt = CountingStt()
    seg_ = VadSegmenter(EnergyVad(), stt, partial_every_s=1.0, min_partial_s=1.0)
    out = [s async for s in seg_.transcribe(chunks(tone(3.5, True), tone(0.6, False)))]
    partials = [s for s in out if not s.is_final]
    finals = [s for s in out if s.is_final]
    assert len(finals) == 1 and len(partials) >= 2
    assert {s.id for s in out} == {finals[0].id}
    assert finals[0].marks["speech_start"] <= finals[0].marks["source"]


async def test_partials_off_by_default():
    seg_ = VadSegmenter(EnergyVad(), CountingStt())
    out = [s async for s in seg_.transcribe(chunks(tone(3.0, True), tone(0.6, False)))]
    assert all(s.is_final for s in out)


def test_llama_server_command_has_speculative_flags(monkeypatch, tmp_path):
    from livetrans.adapters.llm import server as srv

    monkeypatch.setattr(srv.shutil, "which", lambda name: "/bin/llama-server")
    with_draft = srv.LlamaServer("main.gguf", draft_model_path="draft.gguf", draft_max=6)._cmd
    assert with_draft[with_draft.index("-md") + 1] == "draft.gguf"
    assert with_draft[with_draft.index("--spec-draft-n-max") + 1] == "6"
    assert with_draft[with_draft.index("--spec-type") + 1] == "draft-simple"
    ngram = srv.LlamaServer("main.gguf", speculation="ngram-cache")._cmd
    assert "-md" not in ngram and ngram[ngram.index("--spec-type") + 1] == "ngram-cache"
    plain = srv.LlamaServer("main.gguf")._cmd
    assert "-md" not in plain and "--spec-type" not in plain


async def test_file_audio_source_streams_whole_file_plus_tail(tmp_path):
    sf = pytest.importorskip("soundfile")
    from livetrans.adapters.capture.file_source import FileAudioSource

    path = tmp_path / "a.wav"
    sf.write(path, np.zeros(8000, np.float32), 8000)  # 1 s at 8 kHz -> resampled to 16 kHz
    got = [c async for c in FileAudioSource(path, realtime=False, tail_silence_s=0.5).stream()]
    total = sum(len(c.samples) for c in got)
    assert all(c.sample_rate == 16_000 for c in got) and abs(total - 24_000) <= 32


async def test_backlog_of_finished_lines_is_translated_in_one_request():
    rec = Recorder()
    mt = SlowTranslator(delay=0.2)
    pipe = Pipeline(mt, Lang.VI, text_sinks=[rec], stream_partial_mt=False)

    class Src:
        def stream(self):  # four lines arrive while the first is being translated
            return source(
                seg(1, "One.", True), seg(2, "Two.", True), seg(3, "Three.", True), seg(4, "Four.", True)
            )

    await pipe.run_subtitles(Src())
    finals = [e for e in rec.events if e[0] == "final"]
    assert mt.calls < 4  # caught up instead of queueing every line
    assert "Four." in finals[-1][2]
