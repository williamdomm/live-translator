import json

from livetrans.adapters.llm.prompts import ThinkStripper, chat_messages, hymt_messages
from livetrans.application.bench import report
from livetrans.application.bench.metrics import chrf, error_units
from livetrans.application.bench.runners import _write, load_jsonl, mt_rows
from livetrans.cli.app import BENCH_DATA as DATA
from livetrans.config.catalog import CANDIDATES
from livetrans.domain.context import ContextPack
from livetrans.domain.types import Lang, Segment
from livetrans.testing.fakes import FakeTranslator


def test_metrics():
    assert chrf("Anh xin lỗi.", "Anh xin lỗi.") == 100
    assert chrf("abc", "xyz") == 0
    assert 0 < chrf("Anh xin lỗi nhé.", "Anh xin lỗi.") < 100
    assert error_units("I was at work", "I was at the office", "en") == (2, 5)
    assert error_units("今日は暑い", "今日は暑いね", "ja") == (1, 6)


def test_hymt_prompt_includes_context_and_address_rule():
    prev = Segment(0, "Where were you?", translation="Anh đi đâu vậy?")
    msgs = hymt_messages("I'm sorry.", Lang.VI, ContextPack(lines=(prev,)))
    assert len(msgs) == 1 and msgs[0]["role"] == "user"  # Hy-MT3 has no system prompt
    body = msgs[0]["content"]
    assert "[Background Information]" in body and "Where were you? → Anh đi đâu vậy?" in body
    assert "anh/em" in body and body.rstrip().endswith("without any additional explanation.")
    plain = hymt_messages("Hi", Lang.EN, preferences=[])[0]["content"]
    assert plain.startswith("Translate the following text into English")


def test_chat_prompt_uses_system_message():
    msgs = chat_messages("Hi", Lang.JA, ContextPack(glossary={"Mark": "マーク"}))
    assert msgs[0]["role"] == "system" and "マーク" in msgs[0]["content"] and msgs[1]["content"] == "Hi"


def test_think_stripper():
    s = ThinkStripper()
    out = "".join(s.feed(p) for p in ["<thi", "nk>\n\n</th", "ink>\n\nXin", " chào"])
    assert out == "Xin chào"
    s2 = ThinkStripper()
    assert "".join(s2.feed(p) for p in ["Xin", " chào"]) == "Xin chào"


def test_sample_data_is_valid():
    rows = load_jsonl(DATA / "mt_dialogue.jsonl")
    assert len(rows) >= 30
    for r in rows:
        Lang(r["src_lang"]), Lang(r["tgt_lang"])
        assert r["text"] and r["ref"]


async def test_mt_rows_and_report(tmp_path):
    lines = load_jsonl(DATA / "mt_dialogue.jsonl")[:4]
    tr = FakeTranslator()
    rows = await mt_rows(tr, lines)
    assert [len(c.lines) for c in tr.contexts] == [0, 1, 2, 3]
    assert rows[0]["hyp"].startswith("[vi]") and rows[0]["first_ms"] <= rows[0]["total_ms"]
    _write(tmp_path, "mt__fake", rows, {"stage": "mt", "candidate": "fake", "load_s": 1.0})
    _write(tmp_path, "mt__fake2", rows, {"stage": "mt", "candidate": "fake2", "load_s": 2.0})
    report.write_report(tmp_path)
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| mt__fake |" in summary and "| mt__fake2 |" in summary
    review = (tmp_path / "mt_review.md").read_text(encoding="utf-8")
    assert "`mt__fake2`" in review and "en-couple" in review
    assert json.loads((tmp_path / "mt__fake.meta.json").read_text(encoding="utf-8"))["hardware"]["cpu_count"]


def test_profiles_reference_known_candidates():
    from livetrans.config.profiles import PROFILES

    for p in PROFILES.values():
        alternatives = [n for names in p.alternatives.values() for n in names]
        for name in [p.stt, p.batch_stt, p.mt, p.tts["vi"], *alternatives]:
            assert name in CANDIDATES, name


def test_hymt_lite_keeps_context_but_drops_task_list():
    from livetrans.adapters.llm.prompts import BUILDERS

    prev = Segment(0, "Where were you?", translation="Anh đi đâu vậy?")
    pack = ContextPack(
        lines=(prev,), glossary={"Mark": "Mark"}, summary="A couple argues.", address="anh, em"
    )
    body = BUILDERS["hymt-lite"]("I'm sorry.", Lang.VI, pack)[0]["content"]
    assert "[Background Information]" in body and "anh/em" not in body
    assert "Mark translates to Mark" in body and "A couple argues" not in body and "already used" not in body
    full = BUILDERS["hymt"]("I'm sorry.", Lang.VI, pack)[0]["content"]
    assert (
        full.index("Scene so far")
        < full.index("Earlier lines")
        < full.index("already used in this scene: anh, em")
    )
    assert CANDIDATES["hymt3-1.8b-q4"].prompt == "hymt-lite"


def test_gguf_stt_backend_fails_clearly():
    import pytest

    from livetrans.adapters.stt.factory import load
    from livetrans.errors import UnsupportedError

    with pytest.raises(UnsupportedError, match="cohere-nano"):
        load(CANDIDATES["cohere-nano-gguf"], "x.gguf")


async def test_mt_rows_merges_split_sentences_and_joins_refs():
    lines = [r for r in load_jsonl(DATA / "mt_dialogue.jsonl") if r["scene"].endswith("-split")]
    rows = await mt_rows(FakeTranslator(), lines)
    assert [r["merged"] for r in rows] == [2] * (len(lines) // 2)
    assert rows[0]["text"] == "If you walk out that door, don't bother coming back."
    assert rows[2]["text"] == "You always say that and you never mean it."
    assert rows[-1]["text"] == "如果你今天不来，我们就分手。"
    assert rows[0]["ref"].startswith("Nếu anh") and rows[0]["chrf"] is not None


def test_resolve_prefers_a_repo_placed_in_the_models_folder(tmp_path, monkeypatch):
    from livetrans.config.catalog import repo_folder, resolve
    from livetrans.config.settings import get_settings

    monkeypatch.setenv("LIVETRANS_MODELS_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        c = CANDIDATES["cohere-nano"]
        assert resolve(c, allow_download=True) == c.repo  # not placed: library fetches it
        folder = repo_folder(c)
        folder.mkdir(parents=True)
        (folder / "config.json").write_text("{}", encoding="utf-8")
        assert resolve(c, allow_download=False) == str(folder)
    finally:
        get_settings.cache_clear()
