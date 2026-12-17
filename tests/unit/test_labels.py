"""Wording shared by the desktop app and the terminal UI."""

import pytest

from livetrans.domain.types import Lang, Style
from livetrans.i18n import set_language
from livetrans.presentation.labels import (
    LANG_LABELS,
    rough_duration,
    source_names,
    stage_names,
    style_options,
)


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [
        (0, "~1 s"),
        (23.4, "~23 s"),
        (89, "~89 s"),
        (90, "~2 min"),
        (5399, "~90 min"),
        (5400, "~1.5 h"),
        (9000, "~2.5 h"),
    ],
)
def test_rough_duration_switches_units_where_people_would(seconds, shown):
    assert rough_duration(seconds) == shown


def test_every_choice_has_a_label():
    assert set(LANG_LABELS) == set(Lang)
    assert [value for _, value in style_options()] == [s.value for s in Style]
    assert set(stage_names()) == {"speech", "translate", "voice-over"}  # the stages the batch job reports
    assert set(source_names()) == {"sidecar", "stream", "audio"}  # Plan.source values


def test_labels_follow_the_ui_language():
    try:
        set_language("vi")
        assert stage_names()["translate"] != "Translating"
        assert rough_duration(120) != "~2 min"
    finally:
        set_language("en")
    assert stage_names()["translate"] == "Translating"
