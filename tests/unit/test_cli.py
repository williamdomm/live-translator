"""Wrong command-line input is answered with what to change, not with a traceback."""

import re

import pytest
from typer.testing import CliRunner

from livetrans.cli.app import app


@pytest.fixture
def film(tmp_path):
    path = tmp_path / "film.mkv"
    path.write_text("x", encoding="utf-8")
    return str(path)


def _usage_error(*args: str) -> str:
    result = CliRunner().invoke(app, list(args), env={"COLUMNS": "200", "NO_COLOR": "1"})
    assert result.exit_code == 2, result.output
    assert isinstance(result.exception, SystemExit)  # a message, not an unhandled error
    return re.sub(r"\x1b\[[0-9;]*m", "", result.output)  # GitHub Actions gets colours, even inside words


@pytest.mark.parametrize("option", ["--target", "--source"])
def test_an_unknown_language_lists_the_known_ones(film, option):
    message = _usage_error("batch", film, option, "xx")
    assert option in message and all(code in message for code in ("vi", "en", "ja", "zh"))


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (None, "cannot read"),
        ('{"a": ', "not valid JSON"),
        ('["a"]', "must look like"),
        ('{"a": 1}', "must look like"),
    ],
)
def test_a_glossary_that_cannot_be_used_says_why(film, tmp_path, content, says):
    path = tmp_path / "terms.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    message = _usage_error("batch", film, "--glossary", str(path))
    assert "--glossary" in message and says in message


def test_a_glossary_saved_by_a_windows_editor_is_read(tmp_path):
    from livetrans.cli.app import _glossary

    path = tmp_path / "terms.json"
    path.write_text('{"Winterfell": "Lâu đài Winterfell"}', encoding="utf-8-sig")
    assert _glossary(path) == {"Winterfell": "Lâu đài Winterfell"}


def test_an_unknown_profile_lists_the_known_ones(monkeypatch):
    from livetrans.config.profiles import get_profile
    from livetrans.config.settings import get_settings
    from livetrans.errors import UnsupportedError

    with pytest.raises(UnsupportedError, match=r"--profile.*mac-m1, win-940mx"):
        get_profile("mac-m9")
    monkeypatch.setenv("LIVETRANS_PROFILE", "mac-m9")
    get_settings.cache_clear()
    with pytest.raises(UnsupportedError, match="LIVETRANS_PROFILE"):
        get_profile()
