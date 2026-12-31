"""Wrong command-line input is answered with what to change, not with a traceback."""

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
    return result.output


@pytest.mark.parametrize("option", ["--target", "--source"])
def test_an_unknown_language_lists_the_known_ones(film, option):
    message = _usage_error("batch", film, option, "xx")
    assert option in message and all(code in message for code in ("vi", "en", "ja", "zh"))
