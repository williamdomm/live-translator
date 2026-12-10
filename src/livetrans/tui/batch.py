"""Batch screen: choose videos and options, preview the plan, run with progress, stop at any time."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import ClassVar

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

from livetrans.application.batch.discover import VIDEO_EXT, find_videos
from livetrans.application.batch.engines import Engines
from livetrans.application.batch.job import BatchOptions, Plan, clashing_names, plan_video, run_video
from livetrans.config.profiles import Profile, Quality, with_quality
from livetrans.config.settings import get_settings, save_preferences
from livetrans.domain.progress import RateMeter, format_duration
from livetrans.domain.types import Lang, Style
from livetrans.errors import LivetransError
from livetrans.i18n import _, ngettext
from livetrans.tui.labels import LANG_LABELS, style_options

STAGES = {
    "speech": _("Recognizing speech"),
    "translate": _("Translating"),
    "voice-over": _("Making the voice-over"),
}
log = logging.getLogger(__name__)


class RunCancelledError(Exception):
    """Raised from the progress hook when the user presses Stop; finished work stays cached."""


class VideoTree(DirectoryTree):
    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [
            p for p in paths if not p.name.startswith(".") and (p.is_dir() or p.suffix.lower() in VIDEO_EXT)
        ]


def _duration(seconds: float) -> str:
    if seconds < 90:
        return _("~{n} s").format(n=max(1, round(seconds)))
    if seconds < 5400:
        return _("~{n} min").format(n=round(seconds / 60))
    return _("~{n:.1f} h").format(n=seconds / 3600)


def _start_dir() -> Path:
    movies = Path.home() / "Movies"
    return movies if movies.is_dir() else Path.home()


def _places() -> list[tuple[str, Path]]:
    """Where the folder browser can jump to: home, the videos folder, then every drive or volume."""
    home = Path.home()
    places = [(_("Home folder"), home)]
    places += [(f"{_('Videos')} ({d.name})", d) for d in (home / "Movies", home / "Videos") if d.is_dir()]
    if sys.platform == "win32":
        drives = [Path(d) for d in os.listdrives()]  # no disk access, so empty card readers do not stall
    else:
        volumes = Path("/Volumes")
        drives = [Path("/")] + (sorted(volumes.iterdir()) if volumes.is_dir() else [])
    places += [(_("Drive {name}").format(name=str(d).rstrip("\\/") or "/"), d) for d in drives]
    return places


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
        self._current_dir = _start_dir()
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
        self._add(find_videos([self._current_dir]))

    @on(Button.Pressed, "#clear")
    def _clear(self) -> None:
        self._videos.clear()
        self.query_one("#queue", SelectionList).clear_options()
        self.query_one("#plans", DataTable).clear()

    @on(Button.Pressed, "#out-here")
    def _out_here(self) -> None:
        self.query_one("#out-dir", Input).value = str(self._current_dir)

    # ---------------------------------------------------------------- options
    def _out_dir(self) -> Path | None:
        """The chosen results folder, None for next to each video; ValueError says why it cannot be used."""
        raw = self.query_one("#out-dir", Input).value.strip().strip("'\"")
        if not raw:
            return None
        path = Path(raw).expanduser()
        if not path.is_absolute():
            raise ValueError(_("Enter the full path of the results folder"))
        if path.exists() and not path.is_dir():
            raise ValueError(_("The results location is a file, not a folder"))
        if not path.exists() and not Path(path.anchor).exists():
            raise ValueError(_("The drive of the results folder is not available"))
        return path

    def options(self) -> BatchOptions | None:
        outputs = {
            k
            for k, cid in (("text", "#out-text"), ("speech", "#out-speech"))
            if self.query_one(cid, Checkbox).value
        }
        target = Lang(str(self.query_one("#target", Select).value))
        if not outputs:
            self.notify(_("Choose at least one output: subtitles or voice-over"), severity="error")
            return None
        if "speech" in outputs and target is not Lang.VI:
            self.notify(_("Voice-over is only available in Vietnamese for now"), severity="error")
            return None
        try:
            out_dir = self._out_dir()
        except ValueError as exc:
            self.notify(str(exc), severity="error")
            return None
        source = str(self.query_one("#source", Select).value)
        style = Style(str(self.query_one("#style", Select).value))
        if style is not get_settings().style:
            save_preferences(style=style.value)  # remembered for next time
        if out_dir != get_settings().batch_out_dir:
            save_preferences(batch_out_dir=out_dir)
        return BatchOptions(
            out_dir=out_dir,
            style=style,
            to=frozenset(outputs),
            target=target,
            source=None if source == "auto" else Lang(source),
            bilingual=self.query_one("#bilingual", Checkbox).value,
            scene_detect=self.query_one("#scenes", Checkbox).value,
            force=self.query_one("#force", Checkbox).value,
        )

    def profile(self) -> Profile:
        """The hardware profile with the chosen translation quality."""
        value = str(self.query_one("#quality", Select).value)
        return with_quality(self.app.profile, None if value == "auto" else Quality(value))  # type: ignore[attr-defined]

    def selected_videos(self) -> list[Path]:
        chosen = set(self.query_one("#queue", SelectionList).selected)
        return [v for v in self._videos if str(v) in chosen]

    # ------------------------------------------------------------------- plan
    @on(Button.Pressed, "#plan")
    def action_plan(self) -> None:
        opts = self.options()
        videos = self.selected_videos()
        if opts is None:
            return
        if not videos:
            self.notify(_("No video selected"), severity="warning")
            return
        if opts.out_dir and (clashes := clashing_names(videos)):
            self.notify(
                _("Videos with the same name cannot share one results folder: {names}").format(
                    names=", ".join(clashes)
                ),
                severity="error",
            )
            return
        self._make_plans(videos, opts, self.profile(), run_after=False)

    @work(thread=True, exclusive=True, group="plan")
    def _make_plans(self, videos: list[Path], opts: BatchOptions, profile: Profile, run_after: bool) -> None:
        plans: list[Plan] = []
        for v in videos:
            try:
                plans.append(plan_video(v, opts, profile))
            except LivetransError as exc:
                self.app.call_from_thread(
                    self._log, _("[yellow]Skipped[/] {name}: {error}").format(name=v.name, error=exc)
                )
            except Exception as exc:  # unreadable file etc.: report it, keep the UI alive
                log.exception("planning failed for %s", v)
                self.app.call_from_thread(
                    self._log,
                    _("[red]Could not read[/] {name}: {error}").format(name=v.name, error=repr(exc)),
                )
        self.app.call_from_thread(self._show_plans, plans)
        if run_after and plans:
            self.app.call_from_thread(self._start_run, plans, opts, profile)

    def _show_plans(self, plans: list[Plan]) -> None:
        table = self.query_one("#plans", DataTable)
        table.clear()
        names = {
            "sidecar": _("sidecar subtitles"),
            "stream": _("subtitles in the video"),
            "audio": _("audio"),
        }
        for p in plans:
            table.add_row(
                p.video.name,
                names[p.source],
                p.source_lang.value if p.source_lang else _("detect"),
                str(p.est_lines),
                _duration(p.est_s),
                "; ".join(p.notes),
            )
        total = sum(p.est_s for p in plans)
        self._log(_("Plan: {n} videos, rough estimate {time}").format(n=len(plans), time=_duration(total)))

    # -------------------------------------------------------------------- run
    @on(Button.Pressed, "#run")
    def action_run(self) -> None:
        opts = self.options()
        videos = self.selected_videos()
        if opts is None:
            return
        if not videos:
            self.notify(_("No video selected"), severity="warning")
            return
        if opts.out_dir and (clashes := clashing_names(videos)):
            self.notify(
                _("Videos with the same name cannot share one results folder: {names}").format(
                    names=", ".join(clashes)
                ),
                severity="error",
            )
            return
        self._make_plans(videos, opts, self.profile(), run_after=True)

    def _start_run(self, plans: list[Plan], opts: BatchOptions, profile: Profile) -> None:
        self._cancel.clear()
        self._set_running(True)
        self._run(plans, opts, profile, self.query_one("#download", Checkbox).value)

    @on(Button.Pressed, "#stop")
    def action_stop(self) -> None:
        self._cancel.set()
        self._log(
            _("[yellow]Will stop after the current line — finished work is kept; run again to continue.[/]")
        )

    @work(thread=True, exclusive=True, group="run")
    def _run(self, plans: list[Plan], opts: BatchOptions, profile: Profile, allow_download: bool) -> None:
        call = self.app.call_from_thread

        def step(stage: str, done: int, total: int) -> None:
            if self._cancel.is_set():
                raise RunCancelledError
            call(self._progress, stage, done, total)

        async def run_all() -> None:
            log_dir = get_settings().models_dir.parent / "logs"
            with Engines(profile, allow_download, log_dir, style=opts.style) as engines:
                for n, plan in enumerate(plans, 1):
                    if self._cancel.is_set():
                        break
                    call(self._log, f"[b]── [{n}/{len(plans)}] {plan.video.name}[/b]")
                    try:
                        out = await run_video(
                            plan, opts, engines, log=lambda m: call(self._log, m), step=step
                        )
                    except LivetransError as exc:
                        call(self._log, _("[red]Error:[/] {error}").format(error=exc))
                        continue
                    except RunCancelledError:
                        raise
                    except Exception as exc:  # a library failure must not take the whole UI down
                        log.exception("batch run failed for %s", plan.video)
                        call(
                            self._log,
                            _("[red]Unexpected error in {name}:[/] {error}").format(
                                name=plan.video.name, error=repr(exc)
                            ),
                        )
                        continue
                    for kind, path in out.items():
                        call(self._log, f"  [green]✓[/] {kind}: {path}")

        try:
            asyncio.run(run_all())
            call(self._log, _("[yellow]Stopped.[/]") if self._cancel.is_set() else _("[green]All done.[/]"))
        except RunCancelledError:
            call(self._log, _("[yellow]Stopped.[/]"))
        except LivetransError as exc:
            call(self._log, _("[red]Error:[/] {error}").format(error=exc))
        except Exception as exc:  # e.g. a model server that failed to start
            log.exception("batch run failed")
            call(self._log, _("[red]Unexpected error:[/] {error}").format(error=repr(exc)))
        finally:
            call(self._set_running, False)

    # ---------------------------------------------------------------- helpers
    def _progress(self, stage: str, done: int, total: int) -> None:
        if stage != self._stage:
            self._stage, self._meter = stage, RateMeter()
        self._meter.update(done)
        text = f"{STAGES.get(stage, stage)} {100 * done / max(total, 1):.0f}%"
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

    def _log(self, message: str) -> None:
        self.query_one("#log", RichLog).write(message)
