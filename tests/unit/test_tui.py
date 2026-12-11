"""Terminal UI driven headlessly with Textual's pilot (no models, no terminal)."""

from pathlib import Path

import pytest

pytest.importorskip("textual")

from textual.widgets import Checkbox, DataTable, Input, SelectionList, Static

from livetrans.application.live.launcher import live_command
from livetrans.config.catalog import CANDIDATES
from livetrans.config.profiles import PROFILES
from livetrans.tui.app import LivetransApp

SIZE = (140, 45)


async def test_home_shows_profile_and_opens_every_screen():
    app = LivetransApp(PROFILES["win-940mx"])
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert "win-940mx" in str(app.screen.query_one("#sysinfo", Static).render())
        for key, screen in (("m", "ModelsScreen"), ("b", "BatchScreen"), ("l", "LiveScreen")):
            await pilot.press(key)
            await pilot.pause()
            assert type(app.screen).__name__ == screen
            await pilot.press("escape")
            await pilot.pause()
            assert type(app.screen).__name__ == "HomeScreen"


async def test_models_screen_lists_catalog_and_marks_profile_models():
    app = LivetransApp(PROFILES["mac-m1"])
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("m")
        await pilot.pause()
        table = app.screen.query_one("#models-table", DataTable)
        assert table.row_count == len(CANDIDATES)
        first = table.get_row_at(0)
        assert first[0] == "★"  # profile models are listed first


async def test_batch_screen_adds_videos_and_validates_options(tmp_path):
    (tmp_path / "a.mkv").write_text("x", encoding="utf-8")
    (tmp_path / "b.mp4").write_text("x", encoding="utf-8")
    app = LivetransApp(PROFILES["mac-m1"])
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("b")
        await pilot.pause()
        screen = app.screen
        screen.query_one("#path", Input).value = str(tmp_path)
        await pilot.press("tab")  # leave the input focus untouched; submit programmatically below
        screen._current_dir = tmp_path
        screen.query_one("#add-dir").press()
        await pilot.pause()
        assert [v.name for v in screen.selected_videos()] == ["a.mkv", "b.mp4"]
        assert len(screen.query_one("#queue", SelectionList).selected) == 2

        screen.query_one("#out-text", Checkbox).value = False
        await pilot.pause()
        assert screen.options() is None  # nothing to produce
        screen.query_one("#out-speech", Checkbox).value = True
        await pilot.pause()
        opts = screen.options()
        assert opts is not None and opts.to == frozenset({"speech"})
        assert opts.out_dir is None  # next to each video by default


async def test_batch_screen_browser_switches_drive_and_goes_up(tmp_path):
    from textual.widgets import Select

    from livetrans.tui.batch import VideoTree, _places

    places = _places()
    assert any(label.startswith("Drive") for label, _ in places)  # every drive is offered
    assert all(path.is_dir() for _, path in places[:1])

    (tmp_path / "sub").mkdir()
    app = LivetransApp(PROFILES["win-940mx"])
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("b")
        await pilot.pause()
        screen = app.screen
        tree = screen.query_one("#tree", VideoTree)

        picker = screen.query_one("#places", Select)
        picker.set_options([("tmp", str(tmp_path / "sub"))])
        picker.value = str(tmp_path / "sub")
        await pilot.pause()
        assert Path(tree.path) == tmp_path / "sub"
        assert screen._current_dir == tmp_path / "sub"

        screen.query_one("#up").press()
        await pilot.pause()
        assert Path(tree.path) == tmp_path
        assert screen._current_dir == tmp_path


async def test_batch_screen_results_folder_is_checked_and_remembered(tmp_path):
    from livetrans.config.settings import get_settings

    (tmp_path / "a" / "film.mkv").parent.mkdir()
    (tmp_path / "a" / "film.mkv").write_text("x", encoding="utf-8")
    (tmp_path / "b" / "Film.mp4").parent.mkdir()
    (tmp_path / "b" / "Film.mp4").write_text("x", encoding="utf-8")
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")
    app = LivetransApp(PROFILES["mac-m1"])
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("b")
        await pilot.pause()
        screen = app.screen
        field = screen.query_one("#out-dir", Input)
        assert field.value == ""

        field.value = "relative/folder"
        assert screen.options() is None
        field.value = str(tmp_path / "note.txt")
        assert screen.options() is None

        screen._current_dir = tmp_path / "done"  # not created yet: made when the run starts
        screen.query_one("#out-here").press()
        await pilot.pause()
        assert field.value == str(tmp_path / "done")
        opts = screen.options()
        assert opts is not None and opts.out_dir == tmp_path / "done"
        assert get_settings().batch_out_dir == tmp_path / "done"

        # two "film" videos would overwrite each other's results in one folder
        screen._add([tmp_path / "a" / "film.mkv", tmp_path / "b" / "Film.mp4"])
        await pilot.pause()
        screen.action_plan()
        await pilot.pause()
        assert screen.query_one("#plans", DataTable).row_count == 0

        field.value = ""
        opts = screen.options()
        assert opts is not None and opts.out_dir is None
        assert get_settings().batch_out_dir is None

    app = LivetransApp(PROFILES["mac-m1"])
    async with app.run_test(size=SIZE) as pilot:
        from livetrans.config.settings import save_preferences

        save_preferences(batch_out_dir=tmp_path / "done")
        await pilot.press("b")
        await pilot.pause()
        assert app.screen.query_one("#out-dir", Input).value == str(tmp_path / "done")


def test_live_command_line():
    cmd = live_command(
        "screen", "vi", ["text", "speech"], show_source=True, download=False, style="uncensored"
    )
    assert cmd[1:] == [
        "-m",
        "livetrans",
        "live",
        "--source",
        "screen",
        "--to",
        "text,speech",
        "--target",
        "vi",
        "--style",
        "uncensored",
        "--show-source",
    ]


def test_prepare_process_starts_resource_tracker_and_silences_progress_bars(monkeypatch):
    from multiprocessing import resource_tracker

    from livetrans.tui.app import prepare_process

    monkeypatch.delenv("TQDM_DISABLE", raising=False)
    prepare_process()
    import os

    assert os.environ["TQDM_DISABLE"] == "1"
    if os.name == "posix":
        assert resource_tracker._resource_tracker._fd is not None  # running before the UI owns stderr
