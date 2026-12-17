"""Batch screen: choose videos and options, preview the plan, run with progress, stop at any time."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    DirectoryTree,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RichLog,
    Select,
    SelectionList,
)

from livetrans.adapters.platform.places import drives, videos_folder
from livetrans.application.batch.discover import VIDEO_EXT, find_videos
from livetrans.application.batch.job import BatchOptions, Plan
from livetrans.application.batch.runner import (
    BatchForm,
    FormError,
    Level,
    check,
    plan_all,
    profile_for,
    remember,
    run_batch,
)
from livetrans.config.profiles import Profile, Quality
from livetrans.config.settings import get_settings
from livetrans.domain.progress import RateMeter, format_duration
from livetrans.domain.types import Lang, Style
from livetrans.i18n import _, ngettext
from livetrans.presentation.labels import (
    LANG_LABELS,
    rough_duration,
    source_names,
    stage_names,
    style_options,
)

log = logging.getLogger(__name__)
COLORS: dict[Level, str] = {"info": "", "title": "b", "ok": "green", "warning": "yellow", "error": "red"}


class VideoTree(DirectoryTree):
    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [
            p for p in paths if not p.name.startswith(".") and (p.is_dir() or p.suffix.lower() in VIDEO_EXT)
        ]


def _places() -> list[tuple[str, Path]]:
    """Where the folder browser can jump to: home, the videos folder, then every drive or volume."""
    home = Path.home()
    places = [(_("Home folder"), home)]
    places += [(f"{_('Videos')} ({d.name})", d) for d in (home / "Movies", home / "Videos") if d.is_dir()]
    places += [(_("Drive {name}").format(name=str(d).rstrip("\\/") or "/"), d) for d in drives()]
    return places


class _Events:
    """Run events from the worker thread, drawn on the UI thread."""

    def __init__(self, screen: BatchScreen) -> None:
        self.screen = screen
        self.call = screen.app.call_from_thread

    def message(self, text: str, level: Level = "info") -> None:
        self.call(self.screen._log, text, level)

    def progress(self, index: int, stage: str, done: int, total: int) -> None:
        self.call(self.screen._progress, stage, done, total)

    def video_started(self, index: int, plan: Plan) -> None:
        pass

    def video_finished(self, index: int, outputs: dict[str, Path] | None, error: str | None) -> None:
        pass


class BatchScreen(Screen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "app.pop_screen", _("Back")),
        Binding("p", "plan", _("Show plan")),
        Binding("r", "run", _("Start")),
        Binding("s", "stop", _("Stop")),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._videos: list[Path] = []
        self._current_dir = videos_folder()
        self._cancel = threading.Event()
        self._stage = ""
        self._meter = RateMeter()

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="batch-top"):
            with Vertical(id="browser"):
                yield Label(_("1 · Choose videos"), classes="section-title")
                yield Label(_("Click a video to add it, or paste a path and press Enter"), classes="hint")
                yield Input(placeholder=_("Paste a file or folder path…"), id="path")
                with Horizontal(id="places-row"):
                    yield Select(
                        [(label, str(path)) for label, path in _places()],
                        prompt=_("Go to drive or folder…"),
                        id="places",
                    )
                    yield Button(_("↑ Up"), id="up")
                yield VideoTree(self._current_dir, id="tree")
                with Horizontal(classes="buttons"):
                    yield Button(_("Add whole folder"), id="add-dir")
                    yield Button(_("Clear list"), id="clear")
            with Vertical(id="settings"):
                yield Label(_("2 · Queue & options"), classes="section-title")
                yield SelectionList[str](id="queue")
                with Horizontal(classes="row"):
                    yield Select(
                        [(v, k.value) for k, v in LANG_LABELS.items()],
                        value="vi",
                        allow_blank=False,
                        prompt=_("Translate into"),
                        id="target",
                    )
                    yield Select(
                        [(_("Detect source language"), "auto")]
                        + [(v, k.value) for k, v in LANG_LABELS.items()],
                        value="auto",
                        allow_blank=False,
                        id="source",
                    )
                    yield Select(
                        style_options(), value=get_settings().style.value, allow_blank=False, id="style"
                    )
                    yield Select(
                        [
                            (_("Auto"), "auto"),
                            (_("Fast"), Quality.FAST.value),
                            (_("Best"), Quality.BEST.value),
                        ],
                        value="auto",
                        allow_blank=False,
                        id="quality",
                        tooltip=_(
                            "Translation quality. Auto: the recommended model for this machine. Fast: "
                            "Hy-MT3-1.8B. Best: Hy-MT3-7B, which is much slower on a GPU with 2 GB of memory."
                        ),
                    )
                with Horizontal(classes="row"):
                    yield Checkbox(_("Subtitles (.srt)"), value=True, id="out-text")
                    yield Checkbox(_("Voice-over"), value=False, id="out-speech")
                    yield Checkbox(_("Bilingual"), value=False, id="bilingual")
                with Horizontal(classes="row"):
                    yield Checkbox(_("Detect scene cuts"), value=False, id="scenes")
                    yield Checkbox(_("Allow model downloads"), value=False, id="download")
                    yield Checkbox(_("Start over"), value=False, id="force")
                with Horizontal(classes="row", id="out-row"):
                    saved = get_settings().batch_out_dir
                    yield Label(_("Save to"))
                    yield Input(
                        value=str(saved) if saved else "",
                        placeholder=_("Next to each video — or paste a folder"),
                        id="out-dir",
                    )
                    yield Button(_("Use folder on the left"), id="out-here")
                with Horizontal(classes="buttons"):
                    yield Button(_("Show plan"), id="plan")
                    yield Button(_("▶ Start"), id="run", variant="success")
                    yield Button(_("■ Stop"), id="stop", variant="error", disabled=True)
        yield DataTable(id="plans", zebra_stripes=True)
        with Horizontal(id="progress-row"):
            yield Label(_("Ready"), id="stage")
            yield ProgressBar(id="progress", show_eta=False)  # our own estimate skips model start-up
        yield RichLog(id="log", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#plans", DataTable)
        table.add_columns("Video", _("Source"), _("Language"), _("Lines"), _("Estimate"), _("Notes"))

    # ------------------------------------------------------------------ queue
    def _add(self, paths: Iterable[Path]) -> None:
        queue = self.query_one("#queue", SelectionList)
        added = 0
        for p in paths:
            if p not in self._videos:
                self._videos.append(p)
                queue.add_option((p.name, str(p), True))
                added += 1
        self.notify(
            ngettext("Added {n} video", "Added {n} videos", added).format(n=added)
            if added
            else _("Video already in the list")
        )

    @on(DirectoryTree.FileSelected)
    def _file_selected(self, event: DirectoryTree.FileSelected) -> None:
        self._add([event.path])

    @on(DirectoryTree.DirectorySelected)
    def _dir_selected(self, event: DirectoryTree.DirectorySelected) -> None:
        self._current_dir = event.path

    @on(Input.Submitted, "#path")
    def _path_entered(self, event: Input.Submitted) -> None:
        path = Path(event.value.strip().strip("'\"")).expanduser()
        if path.is_dir():
            self._browse(path)
        elif path.is_file() and path.suffix.lower() in VIDEO_EXT:
            self._add([path])
        else:
            self.notify(_("No video file or folder there"), severity="error")

    def _browse(self, path: Path) -> None:
        """Show `path` in the folder browser; it becomes the folder for "Add whole folder"."""
        self._current_dir = path
        self.query_one("#tree", VideoTree).path = path

    @on(Select.Changed, "#places")
    def _place_chosen(self, event: Select.Changed) -> None:
        if event.value is Select.BLANK:
            return
        path = Path(str(event.value))
        if path.is_dir():
            self._browse(path)
        else:
            self.notify(_("That drive is not available"), severity="error")

    @on(Button.Pressed, "#up")
    def _go_up(self) -> None:
        root = Path(self.query_one("#tree", VideoTree).path)
        if root.parent != root:
            self._browse(root.parent)

    @on(Button.Pressed, "#add-dir")
    def _add_dir(self) -> None:
        self._add(find_videos([self._current_dir], strict=False))

    @on(Button.Pressed, "#clear")
    def _clear(self) -> None:
        self._videos.clear()
        self.query_one("#queue", SelectionList).clear_options()
        self.query_one("#plans", DataTable).clear()

    @on(Button.Pressed, "#out-here")
    def _out_here(self) -> None:
        self.query_one("#out-dir", Input).value = str(self._current_dir)

    # ---------------------------------------------------------------- options
    def form(self) -> BatchForm:
        outputs = {
            k
            for k, cid in (("text", "#out-text"), ("speech", "#out-speech"))
            if self.query_one(cid, Checkbox).value
        }
        source = str(self.query_one("#source", Select).value)
        quality = str(self.query_one("#quality", Select).value)
        return BatchForm(
            videos=self.selected_videos(),
            target=Lang(str(self.query_one("#target", Select).value)),
            source=None if source == "auto" else Lang(source),
            outputs=frozenset(outputs),
            style=Style(str(self.query_one("#style", Select).value)),
            quality=None if quality == "auto" else Quality(quality),
            out_dir=self.query_one("#out-dir", Input).value,
            bilingual=self.query_one("#bilingual", Checkbox).value,
            scene_detect=self.query_one("#scenes", Checkbox).value,
            force=self.query_one("#force", Checkbox).value,
        )

    def options(self, need_videos: bool = False) -> BatchOptions | None:
        """The checked options (remembered for next time), or None after telling the user what to change."""
        form = self.form()
        if not need_videos and not form.videos:
            form.videos = [Path("any video")]  # the options alone can be checked before videos are added
        try:
            opts = check(form)
        except FormError as exc:
            self.notify(str(exc), severity="error")
            return None
        remember(opts)
        return opts

    def profile(self) -> Profile:
        """The hardware profile with the chosen translation quality."""
        return profile_for(self.app.profile, self.form().quality)  # type: ignore[attr-defined]

    def selected_videos(self) -> list[Path]:
        chosen = set(self.query_one("#queue", SelectionList).selected)
        return [v for v in self._videos if str(v) in chosen]

    # ------------------------------------------------------------------- plan
    @on(Button.Pressed, "#plan")
    def action_plan(self) -> None:
        if (opts := self.options(need_videos=True)) is not None:
            self._make_plans(self.selected_videos(), opts, self.profile(), run_after=False)

    @work(thread=True, exclusive=True, group="plan")
    def _make_plans(self, videos: list[Path], opts: BatchOptions, profile: Profile, run_after: bool) -> None:
        plans = plan_all(videos, opts, profile, _Events(self))
        self.app.call_from_thread(self._show_plans, plans)
        if run_after and plans:
            self.app.call_from_thread(self._start_run, plans, opts, profile)

    def _show_plans(self, plans: list[Plan]) -> None:
        table = self.query_one("#plans", DataTable)
        table.clear()
        names = source_names()
        for p in plans:
            table.add_row(
                p.video.name,
                names[p.source],
                p.source_lang.value if p.source_lang else _("detect"),
                str(p.est_lines),
                rough_duration(p.est_s),
                "; ".join(p.notes),
            )
        total = sum(p.est_s for p in plans)
        self._log(
            _("Plan: {n} videos, rough estimate {time}").format(n=len(plans), time=rough_duration(total))
        )

    # -------------------------------------------------------------------- run
    @on(Button.Pressed, "#run")
    def action_run(self) -> None:
        if (opts := self.options(need_videos=True)) is not None:
            self._make_plans(self.selected_videos(), opts, self.profile(), run_after=True)

    def _start_run(self, plans: list[Plan], opts: BatchOptions, profile: Profile) -> None:
        self._cancel.clear()
        self._set_running(True)
        self._run(plans, opts, profile, self.query_one("#download", Checkbox).value)

    @on(Button.Pressed, "#stop")
    def action_stop(self) -> None:
        self._cancel.set()
        self._log(
            _("Will stop after the current line — finished work is kept; run again to continue."), "warning"
        )

    @work(thread=True, exclusive=True, group="run")
    def _run(self, plans: list[Plan], opts: BatchOptions, profile: Profile, allow_download: bool) -> None:
        try:
            run_batch(plans, opts, profile, _Events(self), self._cancel, allow_download=allow_download)
        finally:
            self.app.call_from_thread(self._set_running, False)

    # ---------------------------------------------------------------- helpers
    def _progress(self, stage: str, done: int, total: int) -> None:
        if stage != self._stage:
            self._stage, self._meter = stage, RateMeter()
        self._meter.update(done)
        text = f"{stage_names().get(stage, stage)} {100 * done / max(total, 1):.0f}%"
        if (eta := self._meter.eta(total - done)) is not None and done < total:
            text += " · " + _("about {time} left").format(time=format_duration(eta))
        self.query_one("#stage", Label).update(text)
        self.query_one("#progress", ProgressBar).update(total=total, progress=done)

    def _set_running(self, running: bool) -> None:
        self.query_one("#run", Button).disabled = running
        self.query_one("#plan", Button).disabled = running
        self.query_one("#stop", Button).disabled = not running
        if not running:
            self.query_one("#stage", Label).update(_("Ready"))

    def _log(self, message: str, level: Level = "info") -> None:
        text = Text(message, style=COLORS[level])
        self.query_one("#log", RichLog).write(text)
