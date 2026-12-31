"""Files kept between runs survive a crash while they are being written."""

from pathlib import Path

import pytest

from livetrans.adapters.media.subtitles import Cue, load_json, save_json


def test_an_interrupted_save_keeps_the_previous_file(tmp_path, monkeypatch):
    path = tmp_path / "translated.vi.json"
    save_json([Cue(0, 1, "Hello", "Xin chào")], path)

    def cut_off(self, text, **kwargs):
        with self.open("w", encoding="utf-8") as f:
            f.write(text[: len(text) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", cut_off)
    with pytest.raises(OSError, match="disk full"):
        save_json([Cue(0, 1, "Hello", "Xin chào"), Cue(1, 2, "Bye", "Tạm biệt")], path)
    monkeypatch.undo()
    assert [c.translation for c in load_json(path)] == ["Xin chào"]
    assert [p.name for p in tmp_path.iterdir()] == ["translated.vi.json"]  # no half-written file left behind


@pytest.mark.parametrize("damage", ['{"ui_language": "v', "", "[1, 2]"])
def test_the_app_starts_with_a_damaged_preferences_file(damage):
    from livetrans.config import settings

    path = settings.prefs_file()
    path.write_text(damage, encoding="utf-8")
    settings.get_settings.cache_clear()
    assert settings.get_settings().style.value == "natural"
    assert path.with_name("settings.json.damaged").read_text(encoding="utf-8") == damage
    settings.save_preferences(style="clean")  # and preferences can be saved again
    assert settings.get_settings().style.value == "clean"
