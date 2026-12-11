"""A batch run as the user interfaces drive it: check the form, plan the videos, run them one after another
with progress events, stop at any time. Interface-free: the terminal UI and the desktop app both call this
from a worker thread and turn the events into their own widgets."""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from livetrans.application.batch.engines import Engines
from livetrans.application.batch.job import BatchOptions, Plan, clashing_names, plan_video, run_video
from livetrans.config.profiles import Profile, Quality, with_quality
from livetrans.config.settings import get_settings, save_preferences
from livetrans.domain.types import Lang, Style
from livetrans.errors import LivetransError
from livetrans.i18n import _

log = logging.getLogger(__name__)

Level = Literal["info", "title", "ok", "warning", "error"]
Outcome = Literal["done", "stopped", "failed"]


class FormError(ValueError):
    """A choice that cannot work; the message is shown to the user as is (translated)."""


class RunCancelledError(Exception):
    """Raised from the progress hook when the user stops the run; finished work stays cached."""


@dataclass
class BatchForm:
    """What a user interface collects before a run."""

    videos: list[Path]
    target: Lang = Lang.VI
    source: Lang | None = None  # None: detect
    outputs: frozenset[str] = frozenset({"text"})
    style: Style = Style.NATURAL
    quality: Quality | None = None  # None: the model this machine's profile recommends
    out_dir: str = ""  # empty: next to each video
    bilingual: bool = False
    scene_detect: bool = False
    force: bool = False
    mux: bool = True  # also write a .mkv with the new tracks
    glossary: dict[str, str] = field(default_factory=dict)


def results_folder(raw: str) -> Path | None:
    """The chosen results folder, None for next to each video."""
    raw = raw.strip().strip("'\"")
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise FormError(_("Enter the full path of the results folder"))
    if path.exists() and not path.is_dir():
        raise FormError(_("The results location is a file, not a folder"))
    if not path.exists() and not Path(path.anchor).exists():
        raise FormError(_("The drive of the results folder is not available"))
    return path


def check(form: BatchForm) -> BatchOptions:
    """Options for a run, or FormError saying what to change."""
    if not form.videos:
        raise FormError(_("No video selected"))
    if not form.outputs:
        raise FormError(_("Choose at least one output: subtitles or voice-over"))
    if "speech" in form.outputs and form.target is not Lang.VI:
        raise FormError(_("Voice-over is only available in Vietnamese for now"))
    out_dir = results_folder(form.out_dir)
    if out_dir and (clashes := clashing_names(form.videos)):
        raise FormError(
            _("Videos with the same name cannot share one results folder: {names}").format(
                names=", ".join(clashes)
            )
        )
    return BatchOptions(
        to=form.outputs,
        target=form.target,
        source=form.source,
        out_dir=out_dir,
        glossary=form.glossary,
        force=form.force,
        bilingual=form.bilingual,
        scene_detect=form.scene_detect,
        style=form.style,
        mux=form.mux,
    )


def remember(opts: BatchOptions) -> None:
    """Keep the style and results folder for next time."""
    settings = get_settings()
    if opts.style is not settings.style:
        save_preferences(style=opts.style.value)
    if opts.out_dir != settings.batch_out_dir:
        save_preferences(batch_out_dir=opts.out_dir)


def profile_for(base: Profile, quality: Quality | None) -> Profile:
    return with_quality(base, quality)


class BatchEvents(Protocol):
    """What a run reports; called from the worker thread, so implementations hand over to their UI thread."""

    def message(self, text: str, level: Level = "info") -> None: ...

    def progress(self, index: int, stage: str, done: int, total: int) -> None: ...

    def video_started(self, index: int, plan: Plan) -> None: ...

    def video_finished(self, index: int, outputs: dict[str, Path] | None, error: str | None) -> None: ...


def plan_all(videos: list[Path], opts: BatchOptions, profile: Profile, events: BatchEvents) -> list[Plan]:
    """A plan per readable video; unreadable ones are reported and skipped."""
    plans: list[Plan] = []
    for v in videos:
        try:
            plans.append(plan_video(v, opts, profile))
        except LivetransError as exc:
            events.message(_("Skipped {name}: {error}").format(name=v.name, error=exc), "warning")
        except Exception as exc:  # unreadable file etc.: report it, keep the UI alive
            log.exception("planning failed for %s", v)
            events.message(_("Could not read {name}: {error}").format(name=v.name, error=repr(exc)), "error")
    return plans


def run_batch(
    plans: list[Plan],
    opts: BatchOptions,
    profile: Profile,
    events: BatchEvents,
    cancel: threading.Event,
    *,
    allow_download: bool = False,
) -> Outcome:
    """Run every plan in order (blocking: call it from a worker thread). One failing video does not stop
    the others; `cancel` stops after the current line, keeping finished work for the next run."""
    current = 0

    def step(stage: str, done: int, total: int) -> None:
        if cancel.is_set():
            raise RunCancelledError
        events.progress(current, stage, done, total)

    async def run_all() -> None:
        nonlocal current
        log_dir = get_settings().models_dir.parent / "logs"
        with Engines(profile, allow_download, log_dir, style=opts.style) as engines:
            for current, plan in enumerate(plans):
                if cancel.is_set():
                    break
                events.video_started(current, plan)
                events.message(f"[{current + 1}/{len(plans)}] {plan.video.name}", "title")
                try:
                    out = await run_video(plan, opts, engines, log=events.message, step=step)
                except RunCancelledError:
                    events.video_finished(current, None, _("Stopped"))
                    raise
                except LivetransError as exc:
                    events.message(_("Error: {error}").format(error=exc), "error")
                    events.video_finished(current, None, str(exc))
                    continue
                except Exception as exc:  # a library failure must not take the whole run down
                    log.exception("batch run failed for %s", plan.video)
                    events.message(
                        _("Unexpected error in {name}: {error}").format(
                            name=plan.video.name, error=repr(exc)
                        ),
                        "error",
                    )
                    events.video_finished(current, None, repr(exc))
                    continue
                for kind, path in out.items():
                    events.message(f"{kind}: {path}", "ok")
                events.video_finished(current, out, None)

    try:
        asyncio.run(run_all())
    except RunCancelledError:
        events.message(_("Stopped."), "warning")
        return "stopped"
    except LivetransError as exc:
        events.message(_("Error: {error}").format(error=exc), "error")
        return "failed"
    except Exception as exc:  # e.g. a model server that failed to start
        log.exception("batch run failed")
        events.message(_("Unexpected error: {error}").format(error=repr(exc)), "error")
        return "failed"
    if cancel.is_set():
        events.message(_("Stopped."), "warning")
        return "stopped"
    events.message(_("All done."), "ok")
    return "done"
