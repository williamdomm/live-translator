from livetrans.application.live.pipeline import Pipeline
from livetrans.domain.context import ContextManager, SentenceMerger
from livetrans.domain.types import Lang
from livetrans.testing.fakes import ConsoleSink, FakeTranslator, ScriptedSubtitles


async def test_subtitle_to_text_translates_caches_and_measures():
    sink = ConsoleSink()
    mt = FakeTranslator()
    pipe = Pipeline(mt, Lang.VI, text_sinks=[sink], catch_up=False)

    await pipe.run_subtitles(ScriptedSubtitles(["hello there", "bye", "hello there"], interval_s=0))

    assert [s.translation for s in sink.shown] == ["[vi] hello there", "[vi] bye", "[vi] hello there"]
    assert mt.calls == 2  # third line came from the cache
    assert all({"source", "mt_done", "shown"} <= s.marks.keys() for s in sink.shown)
    assert "shown" in pipe.latency.report()


async def test_context_block_window_keeps_prefix_stable():
    mt = FakeTranslator()
    ctx = ContextManager(Lang.VI, min_lines=2, max_lines=4)
    pipe = Pipeline(mt, Lang.VI, text_sinks=[ConsoleSink()], context=ctx, catch_up=False)
    await pipe.run_subtitles(ScriptedSubtitles([f"line {i}" for i in range(7)], interval_s=0))
    sizes = [len(c.lines) for c in mt.contexts]
    assert sizes == [0, 1, 2, 3, 4, 2, 3]  # grows to 4, then drops to 2 in one step
    assert [s.text for s in ctx.lines] == ["line 3", "line 4", "line 5", "line 6"]


async def test_pipeline_merges_split_lines_before_translating():
    mt = FakeTranslator()
    sink = ConsoleSink()
    pipe = Pipeline(mt, Lang.VI, text_sinks=[sink], merger=SentenceMerger(max_wait_s=5))
    await pipe.run_subtitles(
        ScriptedSubtitles(["I told you that...", "...I was at work.", "OK."], interval_s=0)
    )
    assert [s.text for s in sink.shown] == ["I told you that I was at work.", "OK."]
    assert sink.shown[0].parts == (0, 1)


async def test_pipeline_flushes_held_fragment_after_timeout():
    sink = ConsoleSink()
    pipe = Pipeline(FakeTranslator(), Lang.VI, text_sinks=[sink], merger=SentenceMerger(max_wait_s=0.05))
    await pipe.run_subtitles(ScriptedSubtitles(["Wait, I need to", "Go."], interval_s=0.2))
    assert [s.text for s in sink.shown] == ["Wait, I need to", "Go."]
