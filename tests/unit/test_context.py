import asyncio

from livetrans.adapters.llm.memory import parse_terms
from livetrans.application.live.pipeline import Pipeline
from livetrans.domain.context import (
    ContextManager,
    MemoryWorker,
    SentenceMerger,
    needs_continuation,
    term_candidates,
)
from livetrans.domain.types import Lang, Segment
from livetrans.testing.fakes import ConsoleSink, FakeTranslator, ScriptedSubtitles


def seg(i, text, lang=Lang.EN, t=None, tr=None, speaker=None):
    s = Segment(i, text, src_lang=lang, translation=tr, speaker=speaker)
    if t is not None:
        s.marks["source"] = t
    return s


def test_needs_continuation():
    assert needs_continuation("I told you that...", Lang.EN)
    assert needs_continuation("If you walk out that door,", Lang.EN)
    assert needs_continuation("I only came back because", Lang.EN)
    assert needs_continuation("如果你今天不来，", Lang.ZH)
    assert needs_continuation("あなたがそう言うなら、", Lang.JA)
    # no final punctuation is common in subtitles and must NOT hold the line
    assert not needs_continuation("I was at work", Lang.EN)
    assert not needs_continuation("我们分手吧", Lang.ZH)


def test_merger_rules():
    m = SentenceMerger(max_wait_s=1.0, max_parts=2)
    assert m.push(seg(0, "And then he told me that", t=0), 0.0) == [] and m.pending
    out = m.push(seg(1, "nothing was wrong.", t=0.5), 0.5)
    assert [s.text for s in out] == ["And then he told me that nothing was wrong."]
    # a different speaker is never merged into someone else's line
    m.push(seg(2, "Look,", speaker="S1"), 1.0)
    out = m.push(seg(3, "No.", speaker="S2"), 1.1)
    assert [s.text for s in out] == ["Look,", "No."]
    # timeout releases the fragment on its own
    m.push(seg(4, "Because"), 2.0)
    assert m.flush_due(2.5) == [] and [s.text for s in m.flush_due(3.1)] == ["Because"]
    # max_parts caps how much is glued together
    m.push(seg(5, "a,"), 4.0)
    assert [s.text for s in m.push(seg(6, "b,"), 4.1)] == ["a, b,"]


def test_scene_cut_on_silence_keeps_glossary():
    ctx = ContextManager(Lang.VI, scene_gap_s=10)
    ctx.add_terms({"Mark": "Mark"})
    for i, t in enumerate([0, 2, 4]):
        s = seg(i, f"line {i}", t=t, tr="Anh đi đâu vậy em?")
        ctx.begin(s)
        ctx.commit(s)
    assert len(ctx.lines) == 3 and ctx.begin(seg(9, "x", t=6)).address == "anh, em"
    pack = ctx.begin(seg(10, "after a long pause", t=30))
    assert ctx.scene == 1 and pack.lines == () and pack.address == "" and pack.glossary == {"Mark": "Mark"}


def test_address_tracking_per_speaker_and_only_for_vietnamese():
    ctx = ContextManager(Lang.VI)
    for i, (sp, tr) in enumerate([("S1", "Bệ hạ, thần có tin khẩn."), ("S2", "Trẫm biết rồi.")]):
        s = seg(i, f"line {i}", tr=tr, speaker=sp)
        ctx.begin(s)
        ctx.commit(s)
    assert ctx.begin(seg(5, "y")).address == "S1: bệ hạ, thần; S2: trẫm"
    en = ContextManager(Lang.EN)
    s = seg(0, "x", tr="anh em")
    en.commit(s)
    assert en.begin(seg(1, "y")).address == ""


def test_glossary_user_wins_and_first_seen_wins():
    ctx = ContextManager(Lang.VI, glossary={"雁门关": "Nhạn Môn Quan"})
    ctx.add_terms({"雁门关": "cửa ải Yanmen", "镇北将军": "Trấn Bắc tướng quân"})
    ctx.add_terms({"镇北将军": "tướng quân Trấn Bắc"})
    assert ctx.glossary == {"雁门关": "Nhạn Môn Quan", "镇北将军": "Trấn Bắc tướng quân"}


def test_term_candidates():
    assert term_candidates(seg(0, "Leave him to me. I saw Mark at the bar.")) == ["Mark"]
    # known gap: a name that opens a sentence is indistinguishable from a capitalised first word
    assert term_candidates(seg(0, "Mark saw you.")) == []
    assert term_candidates(seg(0, "I told you, I was at work.")) == []
    assert term_candidates(seg(0, "タナカさんはどこ？", Lang.JA)) == ["タナカ"]
    assert term_candidates(seg(0, "传朕旨意，命镇北将军即刻出兵。", Lang.ZH))


def test_parse_terms_rejects_invented_pairs():
    raw = 'Sure: {"Mark": "Mark", "Paris": "Pa-ri", "Bob": "Bốp"}'
    assert parse_terms(raw, "Mark saw you in Paris.", "Mark thấy anh ở Pa-ri.") == {
        "Mark": "Mark",
        "Paris": "Pa-ri",
    }
    assert parse_terms("no json here", "a", "b") == {}


class FakeMemory:
    def __init__(self):
        self.summaries = 0

    async def extract_terms(self, s):
        await asyncio.sleep(0)
        return {w: w for w in term_candidates(s)}

    async def summarize(self, lines, previous, target):
        self.summaries += 1
        return f"{len(lines)} lines so far"


async def test_memory_worker_runs_in_background_and_feeds_next_lines():
    mem = FakeMemory()
    ctx = ContextManager(Lang.VI, summary_every=2)
    mt = FakeTranslator()
    lines = ["Hi there.", "Tell Mark I said hi.", "Sure.", "Bye.", "Later."]
    pipe = Pipeline(
        mt, Lang.VI, text_sinks=[ConsoleSink()], context=ctx, memory=MemoryWorker(mem, mem), catch_up=False
    )  # per-line behaviour; Windows timers (~15 ms) would otherwise let catch-up merge the lines
    await pipe.run_subtitles(ScriptedSubtitles(lines, interval_s=0.01))
    assert ctx.glossary == {"Mark": "Mark"}
    assert mem.summaries >= 1 and ctx.summary.endswith("lines so far")
    assert any(c.glossary for c in mt.contexts[2:]) and any(c.summary for c in mt.contexts[3:])


def test_hanging_lines_in_every_language():
    # Japanese: connective endings, with or without punctuation (Whisper often writes none)
    assert needs_continuation("何があっても", Lang.JA)
    assert needs_continuation("見つかる前に逃げようとしたけど", Lang.JA)
    assert needs_continuation("雨が降ったら", Lang.JA)
    assert not needs_continuation("逃げろ", Lang.JA) and not needs_continuation("行け！", Lang.JA)
    assert not needs_continuation("知らないから。", Lang.JA)  # punctuation closes it
    # Chinese: a hanging connector or preposition; sentence-final 的 / 在 are complete
    assert needs_continuation("如果你今天不走的话我们就", Lang.ZH)  # "...then we"
    assert needs_continuation("如果你不走的话", Lang.ZH)
    assert needs_continuation("我本来想告诉你但是", Lang.ZH)
    assert needs_continuation("他把", Lang.ZH)
    assert not needs_continuation("我会去的", Lang.ZH) and not needs_continuation("我在", Lang.ZH)
    # Vietnamese: a hanging connector; "mà" is a sentence-final particle
    assert needs_continuation("Nếu mày không đi thì", Lang.VI)
    assert needs_continuation("Tao nói rằng", Lang.VI)
    assert not needs_continuation("Đi mà!", Lang.VI) and not needs_continuation("Đi mà", Lang.VI)
    # English: still the connector list
    assert needs_continuation("I told you to keep it with", Lang.EN)
    assert not needs_continuation("No!", Lang.EN)


def test_a_short_reply_is_never_glued_to_the_line_before_it():
    m = SentenceMerger(max_wait_s=1.2)
    assert m.push(seg(0, "雨が降ったら", lang=Lang.JA), 0.0, 0.8) == []  # held, waiting for the rest
    out = m.push(seg(1, "うん", lang=Lang.JA), 1.0)
    assert [s.text for s in out] == ["雨が降ったら", "うん"]  # someone answered: both stay separate
    m.push(seg(2, "I swear that", lang=Lang.EN), 2.0, 2.5)
    out = m.push(seg(3, "No!", lang=Lang.EN), 2.6)
    assert [s.text for s in out] == ["I swear that", "No!"]
    m.push(seg(4, "何があっても", lang=Lang.JA), 4.0, 4.8)
    out = m.push(seg(5, "私の手を離さないで。", lang=Lang.JA), 5.0)
    assert [s.text for s in out] == ["何があっても私の手を離さないで。"]  # joined without a space


def test_recognized_commas_join_only_across_a_short_pause():
    from livetrans.adapters.media.subtitles import Cue
    from livetrans.application.batch.translate import merge_cues

    cues = [
        Cue(0.0, 0.5, "快跑，"),
        Cue(0.98, 1.4, "趴下。"),
        Cue(3.0, 3.6, "静かに、"),
        Cue(3.9, 4.8, "ドア"),
    ]
    assert [c.text for c in merge_cues(cues[:2], Lang.ZH, recognized=True)] == ["快跑，", "趴下。"]
    assert [c.text for c in merge_cues(cues[2:], Lang.JA, recognized=True)] == ["静かに、ドア"]
    assert [c.text for c in merge_cues(cues[:2], Lang.ZH)] == ["快跑，趴下。"]  # subtitle files: the old rule
