"""UI language (gettext catalog) and translation styles."""

import re
from pathlib import Path

import pytest
from babel.messages.extract import extract_from_dir
from babel.messages.pofile import read_po

from livetrans import i18n
from livetrans.adapters.llm.prompts import hymt_lite_messages, hymt_messages
from livetrans.adapters.llm.styles import style_examples
from livetrans.domain.types import Lang, Style

SRC = Path(i18n.__file__).parents[1]
PO = Path(i18n.__file__).parent / "locales/vi/LC_MESSAGES/livetrans.po"
_FIELD = re.compile(r"\{[^{}]*\}")


def _catalog():
    with PO.open("rb") as f:
        return read_po(f, locale="vi")


def test_every_ui_string_has_a_vietnamese_translation_with_the_same_placeholders():
    catalog = _catalog()
    found = {m[2] for m in extract_from_dir(str(SRC)) if m[2]}
    assert found, "extraction found no strings"
    for msgid in found:
        msg = catalog.get(msgid)
        assert msg is not None and msg.string, f"missing Vietnamese for {msgid!r}"
        ids = msgid if isinstance(msgid, tuple) else (msgid,)
        strings = msg.string if isinstance(msg.string, tuple) else (msg.string,)
        for s in strings:
            assert sorted(_FIELD.findall(s)) == sorted(_FIELD.findall(ids[-1])), msgid


def test_switching_language():
    try:
        i18n.set_language("vi")
        assert i18n._("Live translation") == "Dịch trực tiếp"
        assert i18n.ngettext("Added {n} video", "Added {n} videos", 2).format(n=2) == "Đã thêm 2 video"
        i18n.set_language("en")
        assert i18n._("Live translation") == "Live translation"
        with pytest.raises(ValueError, match="unsupported UI language"):
            i18n.set_language("fr")
    finally:
        i18n.set_language("en")


def test_preferences_are_saved_and_env_still_wins(tmp_path, monkeypatch):
    from livetrans.config import settings as s

    monkeypatch.setattr(s, "prefs_file", lambda: tmp_path / "settings.json")
    monkeypatch.delenv("LIVETRANS_UI_LANGUAGE")
    s.get_settings.cache_clear()
    try:
        assert s.get_settings().ui_language == "en" and s.get_settings().style is Style.NATURAL
        saved = s.save_preferences(ui_language="vi", style="uncensored")
        assert saved.ui_language == "vi" and saved.style is Style.UNCENSORED
        monkeypatch.setenv("LIVETRANS_UI_LANGUAGE", "en")
        s.get_settings.cache_clear()
        assert s.get_settings().ui_language == "en" and s.get_settings().style is Style.UNCENSORED
        assert s.save_preferences(batch_out_dir=tmp_path / "out").batch_out_dir == tmp_path / "out"
        assert s.save_preferences(batch_out_dir=None).batch_out_dir is None  # back to the default
        with pytest.raises(ValueError, match="not a saved preference"):
            s.save_preferences(models_dir="/tmp")
        with pytest.raises(ValueError, match="ui_language"):
            s.save_preferences(ui_language="fr")
    finally:
        s.get_settings.cache_clear()


@pytest.mark.parametrize("target", list(Lang))
def test_style_examples_never_use_the_target_language_as_source(target):
    assert style_examples(Style.NATURAL, target) == []
    for style in (Style.UNCENSORED, Style.CLEAN):
        pairs = style_examples(style, target)
        assert len(pairs) == 3
        for src, _tgt in pairs:
            assert src not in {t for _s, t in style_examples(style, target)}


def test_style_examples_reach_both_prompts_and_natural_prompt_is_unchanged():
    natural = hymt_messages("Shut up!", Lang.VI)[0]["content"]
    assert "Style examples" not in natural
    raw = hymt_messages("Shut up!", Lang.VI, style=Style.UNCENSORED)[0]["content"]
    assert "Style examples" in raw and "Địt mẹ mày, thằng chó!" in raw
    assert raw.index("Style examples") < raw.index("[Source Text]")
    lite = hymt_lite_messages("Shut up!", Lang.VI, style=Style.CLEAN)[0]["content"]
    assert "Biến đi, đồ tồi!" in lite


def test_style_terms_are_found_only_where_the_line_has_them():
    from livetrans.adapters.llm.styles import style_terms

    assert style_terms(Style.NATURAL, "Fuck you!", Lang.VI) == {}
    assert style_terms(Style.UNCENSORED, "Fuck you!", Lang.EN) == {}  # word lists are for Vietnamese
    assert style_terms(Style.UNCENSORED, "I love you, Mom.", Lang.VI) == {}
    assert style_terms(Style.UNCENSORED, "Holy SHIT, we're fucked.", Lang.VI) == {
        "shit": "đù má",
        "fucked": "toang",
    }
    assert "shit" not in style_terms(Style.UNCENSORED, "Shitake mushrooms", Lang.VI)
    assert style_terms(Style.CLEAN, "他妈的，混蛋！", Lang.VI) == {"他妈的": "trời ạ"}
    assert style_terms(Style.UNCENSORED, "このクソ野郎！", Lang.VI) == {"クソ野郎": "thằng chó"}
    assert style_terms(Style.UNCENSORED, "Shit. You piece of shit!", Lang.VI) == {
        "shit": "đù má",
        "piece of shit": "thằng chó",
    }


def test_style_terms_join_the_glossary_but_the_film_glossary_wins():
    from livetrans.domain.context import ContextPack

    msg = hymt_messages("You bastard!", Lang.VI, style=Style.UNCENSORED)[0]["content"]
    assert "bastard translates to thằng chó chết" in msg
    ctx = ContextPack(glossary={"bastard": "Bastard"})  # e.g. a character's nickname
    msg = hymt_messages("You bastard!", Lang.VI, ctx, style=Style.UNCENSORED)[0]["content"]
    assert "bastard translates to Bastard" in msg and "thằng chó chết" not in msg


def test_small_model_prompt_leaves_out_the_next_lines():
    from livetrans.domain.context import ContextPack

    ctx = ContextPack(upcoming=("You piece of shit, you lied to me.",))
    assert "Next lines" in hymt_messages("Shut up!", Lang.VI, ctx)[0]["content"]
    assert "Next lines" not in hymt_lite_messages("Shut up!", Lang.VI, ctx)[0]["content"]


def test_config_command_saves_and_clears_the_results_folder(tmp_path):
    from typer.testing import CliRunner

    from livetrans.cli.app import app
    from livetrans.config.settings import get_settings

    runner = CliRunner()
    assert runner.invoke(app, ["config", "--batch-out", str(tmp_path)]).exit_code == 0
    assert get_settings().batch_out_dir == tmp_path.resolve()
    result = runner.invoke(app, ["config", "--batch-out", ""])
    assert result.exit_code == 0 and "next to each video" in result.output
    assert get_settings().batch_out_dir is None
