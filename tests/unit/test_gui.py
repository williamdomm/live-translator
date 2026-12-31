"""Desktop app driven offscreen (no display, no models)."""

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from livetrans.application.batch.job import Plan
from livetrans.config.profiles import PROFILES
from livetrans.domain.types import Lang


@pytest.fixture
def window(tmp_path, monkeypatch):
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "qt"))
    app = QApplication.instance() or QApplication([])
    from livetrans.gui import app as gui

    win = gui.MainWindow(PROFILES["mac-m1"])
    yield win
    win.batch._running = False  # never ask "quit while translating?" at the end of a test
    win.close()
    app.processEvents()


def _wait(predicate, seconds=10.0):
    import time

    end = time.time() + seconds
    while time.time() < end and not predicate():
        QApplication.processEvents()
        time.sleep(0.02)
    return predicate()


def test_window_has_the_four_places_and_shortcut_pages(window):
    assert window.stack.count() == 4
    for i in range(4):
        window.show_page(i)
        assert window.stack.currentIndex() == i
        assert window.nav.button(i).isChecked()
    window.show_page(99)  # an unknown saved page falls back to the first
    assert window.stack.currentIndex() == 0
    assert window.windowTitle() == "Translate videos — livetrans"
    window.show_page(2)
    assert window.windowTitle() == "Models — livetrans"


def test_batch_page_lists_dropped_videos_and_plans_them(window, tmp_path, monkeypatch):
    import livetrans.gui.pages.batch as page_mod

    films = tmp_path / "films"
    films.mkdir()
    for name in ("b.mkv", "a.mp4", "notes.txt"):
        (films / name).write_text("x", encoding="utf-8")

    def fake_plan_all(videos, opts, profile, events):
        info = type("Info", (), {"duration": 600.0})()
        return [Plan(v, info, "audio", None, Lang.EN, est_s=120.0) for v in videos if v.name != "b.mkv"]

    monkeypatch.setattr(page_mod, "plan_all", fake_plan_all)
    batch = window.batch
    assert not batch.start_btn.isEnabled()  # nothing to run yet
    batch.add_paths([films])  # a dropped folder: its videos are added, other files ignored
    assert [r.path.name for r in batch.rows] == ["a.mp4", "b.mkv"]
    assert _wait(lambda: all(r.status != "Checking…" for r in batch.rows))
    assert [r.status for r in batch.rows] == ["Ready", "Cannot read"]
    cell = batch.table.cellWidget(0, 0)
    assert "audio" in cell.meta.text() and batch.start_btn.isEnabled()
    assert "rough estimate" in batch.status.text()

    batch.add_paths([films / "a.mp4"])  # already listed
    assert len(batch.rows) == 2
    batch.table.selectRow(1)
    batch.remove_selected()
    assert [r.path.name for r in batch.rows] == ["a.mp4"]
    batch.clear()
    assert not batch.rows and not batch.start_btn.isEnabled()


def test_batch_form_follows_the_options(window):
    batch = window.batch
    batch.target.setCurrentIndex(batch.target.findData("en"))
    assert not batch.out_speech.isEnabled()  # voice-over is Vietnamese only
    batch.target.setCurrentIndex(batch.target.findData("vi"))
    batch.out_speech.setChecked(True)
    form = batch.form()
    assert form.target is Lang.VI and form.outputs == frozenset({"text", "speech"})
    assert form.out_dir == "" and form.quality is None and form.mux is False


def test_models_page_offers_only_missing_required_models(window, monkeypatch):
    models = window.models
    needed = {c.name for c in models.needed()}
    assert PROFILES["mac-m1"].memory_llm not in needed  # optional helper never blocks the start
    assert window.banner.isVisibleTo(window) == bool(needed)


def test_language_change_rebuilds_the_window_in_vietnamese(window, tmp_path, monkeypatch):
    from livetrans.config.settings import get_settings
    from livetrans.gui import app as gui
    from livetrans.i18n import set_language

    monkeypatch.setenv("LIVETRANS_UI_LANGUAGE", "vi")  # tests pin English through this variable
    get_settings.cache_clear()
    try:
        film = tmp_path / "film.mkv"
        film.write_text("x", encoding="utf-8")
        window.batch.add_paths([film])
        window.show_page(3)
        gui.relaunch(window)
        new = gui._windows[0]
        assert new is not window and new.stack.currentIndex() == 3  # back on Settings
        assert new.batch.queued() == [film]  # the queue survives
        assert new.nav.button(0).text().endswith("Dịch video")
        new.close()
    finally:
        monkeypatch.setenv("LIVETRANS_UI_LANGUAGE", "en")
        get_settings.cache_clear()
        set_language("en")


def test_live_page_builds_the_child_command(window, monkeypatch):
    started = {}

    class FakeProc:
        stdout = iter([b"listening\n"])

        def poll(self):
            return None

        def wait(self):
            return 0

        def terminate(self):
            started["stopped"] = True

    def fake_popen(cmd, **kwargs):
        started["cmd"] = cmd
        return FakeProc()

    import livetrans.gui.pages.live as live_mod

    monkeypatch.setattr(live_mod.subprocess, "Popen", fake_popen)
    live = window.live
    live.out_speech.setChecked(False)
    live.start_btn.click()
    cmd = started["cmd"]
    assert cmd[cmd.index("live") :][:3] == ["live", "--source", "audio"] and "--download" in cmd
    assert _wait(lambda: live.start_btn.text() == "Start")  # the fake process ended at once


def test_each_video_shows_its_own_progress_and_the_total_is_weighted(window, tmp_path, monkeypatch):
    import livetrans.gui.pages.batch as page_mod
    from livetrans.gui.widgets import ProgressCell

    films = [tmp_path / f"{n}.mkv" for n in ("short", "long")]
    for f in films:
        f.write_text("x", encoding="utf-8")

    def fake_plan_all(videos, opts, profile, events):
        info = type("Info", (), {"duration": 600.0})()
        return [
            Plan(v, info, "audio", None, Lang.EN, est_s=100.0 if "short" in v.name else 300.0) for v in videos
        ]

    monkeypatch.setattr(page_mod, "plan_all", fake_plan_all)
    batch = window.batch
    batch.add_paths(films)
    assert _wait(lambda: all(r.plan for r in batch.rows))
    batch._run_rows = [0, 1]
    for r in batch.rows:
        r.stages = page_mod.stage_shares(r.plan, voice_over=False)
    batch._set_running(True)
    batch._started(0)
    batch._progress(0, "speech", 1, 1)  # recognition finished: 35 % of an audio video
    batch._progress(0, "translate", 1, 2)  # half the translation: 35 + 32.5 %
    cell = batch.table.cellWidget(0, 1)
    assert isinstance(cell, ProgressCell) and not cell.bar.isHidden()
    assert cell.bar.value() == 675 and "68%" in cell.text.text()
    batch._finished(0, {"srt": films[0]}, None)
    assert cell.bar.value() == 1000 and batch.rows[0].kind == "ok"
    waiting = batch.table.cellWidget(1, 1)
    assert isinstance(waiting, ProgressCell) and waiting.bar.isHidden()
    first, second = (r.plan.est_s for r in batch.rows)
    assert batch.progress.value() == round(1000 * first / (first + second))  # weighted by estimated time
    assert page_mod.stage_shares(batch.rows[0].plan, voice_over=True)[-1] == ("voice-over", 0.3)


def test_logo_and_every_icon_render(window):
    from livetrans.gui import icons

    assert not icons.app_icon().isNull() and not icons.logo_pixmap(64).isNull()
    for name in [*icons._STROKE, *icons._FILLED]:
        assert not icons.icon(name, "accent", 18).pixmap(18, 18).isNull(), name


def test_long_names_end_in_an_ellipsis_and_show_in_full_on_hover(window):
    from livetrans.gui.widgets import ElidedLabel

    name = "The.Extremely.Long.Movie.Title.Directors.Cut.Remastered.2026.1080p.BluRay.x264-GROUP.mkv"
    label = ElidedLabel(name, "name")
    label.resize(160, 20)
    label.show()
    QApplication.processEvents()
    assert label.text().endswith("…") and len(label.text()) < len(name)
    assert label.toolTip().startswith(name) and label.full_text() == name
    assert label.sizeHint().width() < 400 or label.sizePolicy().horizontalPolicy().name == "Ignored"
    label.resize(2000, 20)
    QApplication.processEvents()
    assert label.text() == name and label.toolTip() == ""  # fits: nothing hidden, no tooltip needed


def test_overlay_scroll_bar_keeps_the_content_width(window):
    from PySide6.QtWidgets import QPlainTextEdit

    from livetrans.gui.widgets import overlay_scrolling

    box = QPlainTextEdit()
    overlay_scrolling(box)
    box.resize(300, 120)
    box.show()
    QApplication.processEvents()
    before = box.viewport().width()
    box.setPlainText("\n".join(f"line {i}" for i in range(200)))
    QApplication.processEvents()
    bar = box.property("overlay")
    assert bar.isVisible() and box.viewport().width() == before  # the bar floats, the text keeps its width
    bar.setValue(bar.maximum())
    assert box.verticalScrollBar().value() == box.verticalScrollBar().maximum()


def test_settings_show_the_app_version(window):
    from livetrans import __version__

    assert window.settings.version.text().endswith(__version__)


def test_videos_dropped_anywhere_on_the_page_are_added(window, tmp_path, monkeypatch):
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent

    import livetrans.gui.pages.batch as page_mod

    monkeypatch.setattr(page_mod, "plan_all", lambda videos, opts, profile, events: [])
    film = tmp_path / "dropped.mkv"
    film.write_text("x", encoding="utf-8")
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(film))])
    event = QDropEvent(
        QPointF(5, 5), Qt.DropAction.CopyAction, data, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
    )
    window.batch.dropEvent(event)
    assert [r.path.name for r in window.batch.rows] == ["dropped.mkv"]


def test_open_shortcut_on_the_translate_page_opens_the_file_chooser(window, monkeypatch):
    from PySide6.QtGui import QKeySequence, QShortcut

    opened = []
    monkeypatch.setattr(window.batch, "_choose_files", lambda: opened.append(True))
    shortcuts = [
        s
        for s in window.batch.findChildren(QShortcut)
        if s.key() == QKeySequence(QKeySequence.StandardKey.Open)
    ]
    assert len(shortcuts) == 1
    shortcuts[0].activated.emit()
    assert opened == [True]


def test_ctrl_return_presses_start_only_when_it_can(window):
    from PySide6.QtGui import QKeySequence, QShortcut

    pressed = []
    window.batch.start_btn.clicked.connect(lambda: pressed.append(True))
    run = next(s for s in window.batch.findChildren(QShortcut) if s.key() == QKeySequence("Ctrl+Return"))
    run.activated.emit()  # no videos yet: Start is disabled, nothing happens
    assert pressed == []


def test_live_page_remembers_show_original_line(window, monkeypatch):
    import livetrans.gui.pages.live as live_mod

    class Ended:
        stdout = iter([])

        def poll(self):
            return 0

        def wait(self):
            return 0

    monkeypatch.setattr(live_mod.subprocess, "Popen", lambda cmd, **kw: Ended())
    window.live.show_source.setChecked(True)
    window.live.start_btn.click()
    assert live_mod.LivePage().show_source.isChecked()  # a new page (next launch) starts ticked


def test_more_options_are_remembered_except_start_over(window):
    from livetrans.gui.pages.batch import BatchPage

    batch = window.batch
    batch.bilingual.setChecked(True)
    batch.scenes.setChecked(True)
    batch.force.setChecked(True)
    batch.quality.setCurrentIndex(batch.quality.findData("fast"))
    again = BatchPage(PROFILES["mac-m1"])  # the next launch
    assert again.bilingual.isChecked() and again.scenes.isChecked()
    assert again.quality.currentData() == "fast"
    assert not again.force.isChecked()


def test_details_log_can_be_copied(window):
    from PySide6.QtWidgets import QPushButton

    window.batch.log_view.appendPlainText("── [1/1] film.mkv")
    copy = next(b for b in window.batch.findChildren(QPushButton) if b.text() == "Copy")
    copy.click()
    assert QApplication.clipboard().text() == "── [1/1] film.mkv" and copy.text() == "Copied"


def _queue(batch, *names: str) -> list:
    """Rows as after adding videos, without planning them."""
    from pathlib import Path

    from livetrans.gui.pages.batch import Row

    for name in names:
        batch.rows.append(Row(Path("/films") / name, status="Ready"))
        batch._add_table_row()
    batch._summary()
    return batch.rows


def test_the_end_of_a_run_is_reported_as_it_was(window, tmp_path):
    batch = window.batch
    done, unreadable = _queue(batch, "a.mkv", "b.mkv")
    unreadable.kind = "error"  # never planned, so not part of the run
    batch._run_rows = [0]
    batch._done("failed")  # e.g. the translation server did not start
    assert "Could not finish" in batch.status.text()
    done.kind, done.outputs = "ok", {"srt": tmp_path / "a.srt"}
    batch._done("done")
    assert batch.status.text() == "Done: 1 video translated."


def test_the_row_menu_acts_on_the_row_under_the_pointer(window):
    batch = window.batch
    _queue(batch, "a.mkv", "b.mkv", "c.mkv")
    batch.table.selectRow(0)
    batch._menu_for(2).actions()[-1].trigger()  # "Remove from the list"
    assert [r.path.name for r in batch.rows] == ["a.mkv", "b.mkv"]


def test_the_results_folder_is_the_same_on_both_pages(window, tmp_path):
    from livetrans.config.settings import save_preferences

    window.settings._set_out(tmp_path)
    assert window.batch.form().out_dir == str(tmp_path)
    window.settings._set_out(None)
    assert window.batch.form().out_dir == ""
    save_preferences(batch_out_dir=tmp_path)  # as when a run is started with another folder
    window.show_page(3)
    assert window.settings.out_label.text() == str(tmp_path)


def test_a_language_change_waits_for_whatever_is_running(window):
    from livetrans.gui import app as gui

    window.show()
    gui._windows[:] = [window]
    window.models._busy = True  # a download; a run and a live session count too
    gui.relaunch(window, tell=False)
    assert gui._windows == [window] and window.isVisible()
    window.models._busy = False
    assert _wait(lambda: gui._windows != [window], seconds=5)
    gui._windows[0].close()


def test_the_open_window_follows_a_switch_to_dark_mode(window):
    from livetrans.gui import app as gui
    from livetrans.gui import theme

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    gui._windows[:] = [window]
    window.show_page(2)
    try:
        theme.apply(app, dark=False)
        gui.follow_system_colours(app, dark=False)
        assert gui._windows == [window]  # nothing changed: the window stays
        gui.follow_system_colours(app, dark=True)
        new = gui._windows[0]
        assert theme.tokens() is theme.DARK and new is not window and new.stack.currentIndex() == 2
        new.close()
    finally:
        theme.apply(app, dark=False)


def test_download_problems_are_shown_before_and_after(window, monkeypatch):
    import livetrans.gui.pages.models as page_mod

    models, tried = window.models, []

    def fail_first(candidate, profile):
        tried.append(candidate.name)
        if len(tried) == 1:
            raise OSError("connection lost")

    monkeypatch.setattr(page_mod, "download", fail_first)
    monkeypatch.setattr(page_mod, "free_gb", lambda: 1.2)
    models.download(["hymt3-1.8b-q4"])  # one model's own button checks the space as well
    assert tried == [] and "Not enough space" in models.activity.text()
    monkeypatch.setattr(page_mod, "free_gb", lambda: 500.0)
    models.download(["hymt3-1.8b-q4", "cohere-nano"])
    assert _wait(lambda: not models._busy)
    assert len(tried) == 2 and "connection lost" in models.activity.text()
