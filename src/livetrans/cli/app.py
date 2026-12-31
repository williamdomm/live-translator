"""`livetrans` command line (Typer). Thin layer: parse options, call the application layer, print."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from livetrans.config.catalog import CANDIDATES
from livetrans.config.profiles import PROFILES, Quality, get_profile, with_quality
from livetrans.config.runtime import self_command
from livetrans.config.settings import get_settings, save_preferences
from livetrans.domain.types import Lang, Style
from livetrans.errors import LivetransError
from livetrans.i18n import LANGUAGES, _

app = typer.Typer(
    invoke_without_command=True,
    add_completion=False,
    help="Local movie translation (vi · en · ja · zh): live overlay / voice-over and whole videos.",
)
bench_app = typer.Typer(no_args_is_help=True, help="Benchmark candidate models on this machine.")
app.add_typer(bench_app, name="bench")
console = Console()

ROOT = Path(__file__).resolve().parents[3]
BENCH_DATA = ROOT / "bench" / "data"
LANGS = [lang.value for lang in Lang]
STYLE_HELP = (
    "natural; uncensored (keep tone, emotion and swearing as strong as the original); "
    "clean (family-friendly). Default: the saved preference."
)


def _outputs(value: str) -> frozenset[str]:
    out = frozenset(v.strip() for v in value.split(",") if v.strip())
    if not out or not out <= {"text", "speech"}:
        raise typer.BadParameter("use text, speech or text,speech")
    return out


def _setup_logging(verbose: bool) -> None:
    """The console shows the app's own progress messages (translated) plus warnings; technical detail from
    the app and its libraries (server start-up, model loading) goes to a log file, or to the console with
    --verbose."""
    from logging.handlers import RotatingFileHandler

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else get_settings().log_level)
    shown = RichHandler(console=console, show_path=False, rich_tracebacks=True)
    shown.setLevel(logging.DEBUG if verbose else logging.WARNING)
    root.handlers = [shown]
    log_dir = get_settings().models_dir.parent / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        to_file = RotatingFileHandler(
            log_dir / "livetrans.log", maxBytes=5_000_000, backupCount=2, encoding="utf-8"
        )
    except OSError:  # read-only or full disk: run without a log file
        pass
    else:
        to_file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(to_file)
    for noisy in ("httpx", "httpcore", "openai", "huggingface_hub"):  # one line per HTTP call otherwise
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _print_version(value: bool) -> None:
    if value:
        from livetrans import __version__

        console.print(f"livetrans {__version__}")
        raise typer.Exit


@app.callback()
def _setup(
    ctx: typer.Context,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Debug logging.")] = False,
    version: Annotated[
        bool,
        typer.Option("--version", callback=_print_version, is_eager=True, help="Show the version and exit."),
    ] = False,
) -> None:
    """Without a command, opens the desktop app (or the terminal UI where Qt is not installed)."""
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to a legacy code page
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    _setup_logging(verbose)
    if ctx.invoked_subcommand is None:
        try:
            import PySide6  # noqa: F401 - the desktop app needs Qt
        except ImportError:
            ui()
        else:
            gui()


@app.command()
def gui(
    profile: Annotated[str | None, typer.Option(help="Hardware profile (default by OS).")] = None,
) -> None:
    """Desktop app: translate videos, live translation, models and settings in one window."""
    from livetrans.gui.app import run

    raise typer.Exit(run(get_profile(profile)))


@app.command()
def ui(profile: Annotated[str | None, typer.Option(help="Hardware profile (default by OS).")] = None) -> None:
    """Interactive terminal UI: pick videos, run batch jobs, start live mode, manage models."""
    from livetrans.tui.app import run

    run(get_profile(profile))


# ------------------------------------------------------------------------------- live
@app.command()
def live(
    source: Annotated[
        str, typer.Option(help="audio (system audio) or screen (on-screen subtitles, OCR).")
    ] = "audio",
    to: Annotated[str, typer.Option(help="text, speech or text,speech")] = "text",
    target: Annotated[Lang, typer.Option(help="Target language.")] = Lang.VI,
    source_lang: Annotated[Lang | None, typer.Option("--source-lang", help="Default: detect.")] = None,
    show_source: Annotated[bool, typer.Option(help="Show the original line under the translation.")] = False,
    profile: Annotated[str | None, typer.Option(help="Hardware profile (default by OS).")] = None,
    download: Annotated[bool, typer.Option(help="Allow fetching missing model weights.")] = False,
    style: Annotated[Style | None, typer.Option(help=STYLE_HELP)] = None,
) -> None:
    """Translate what is playing right now into an overlay and/or a voice-over."""
    from livetrans.application.live.session import LiveOptions, run_live

    if source not in ("audio", "screen"):
        raise typer.BadParameter("source must be audio or screen")
    opts = LiveOptions(
        source=source,  # type: ignore[arg-type]
        outputs=_outputs(to),
        target=target,
        source_lang=source_lang,
        show_source=show_source,
        allow_download=download,
        log_dir=get_settings().models_dir.parent / "logs",
        style=style or get_settings().style,
    )
    run_live(opts, get_profile(profile))


# ------------------------------------------------------------------------------ batch
def _results_folder(out: Path | None, videos: list[Path]) -> Path | None:
    """--out, else the folder saved in the app, else None (next to each video)."""
    from livetrans.application.batch.job import clashing_names

    out = out or get_settings().batch_out_dir
    if out and (clashes := clashing_names(videos)):
        raise LivetransError(
            _("Videos with the same name cannot share one results folder: {names}").format(
                names=", ".join(clashes)
            )
        )
    return out


def _glossary(path: Path) -> dict[str, str]:
    """The user's terms, or a usage error saying what is wrong with the file."""
    shape = '{"source term": "translation"}'
    try:
        terms = json.loads(path.read_text(encoding="utf-8-sig"))  # Windows editors may add a byte-order mark
    except OSError as exc:
        raise typer.BadParameter(f"cannot read {path}: {exc.strerror}", param_hint="--glossary") from exc
    except ValueError as exc:
        raise typer.BadParameter(f"{path.name} is not valid JSON: {exc}", param_hint="--glossary") from exc
    if not isinstance(terms, dict) or not all(isinstance(v, str) for v in terms.values()):
        raise typer.BadParameter(f"{path.name} must look like {shape}", param_hint="--glossary")
    return terms


@app.command()
def batch(
    inputs: Annotated[list[Path], typer.Argument(help="Video files and/or folders.")],
    to: Annotated[str, typer.Option(help="text, speech or text,speech")] = "text",
    target: Annotated[Lang, typer.Option(help="Target language.")] = Lang.VI,
    source: Annotated[Lang | None, typer.Option(help="Source language (default: detect).")] = None,
    select: Annotated[str | None, typer.Option(help="Which videos from the list, e.g. 1,3-5.")] = None,
    pick: Annotated[bool, typer.Option(help="Choose videos interactively.")] = False,
    out: Annotated[
        Path | None,
        typer.Option(help="Results folder (default: the one saved in the app, else next to each video)."),
    ] = None,
    profile: Annotated[str | None, typer.Option(help="Hardware profile (default by OS).")] = None,
    glossary: Annotated[Path | None, typer.Option(help='JSON {"source term": "translation"}.')] = None,
    bilingual: Annotated[bool, typer.Option(help="Original line under the translation.")] = False,
    scene_detect: Annotated[
        bool, typer.Option(help="Reset context at real scene cuts (needs 'scenes' extra).")
    ] = False,
    mux: Annotated[bool, typer.Option(help="Also write <video>.<lang>.mkv with the new tracks.")] = True,
    recursive: Annotated[bool, typer.Option(help="Look into sub-folders.")] = True,
    force: Annotated[bool, typer.Option(help="Redo everything, ignore cached steps.")] = False,
    dry_run: Annotated[bool, typer.Option(help="Only show the plan and a time estimate.")] = False,
    download: Annotated[bool, typer.Option(help="Allow fetching missing model weights.")] = False,
    style: Annotated[Style | None, typer.Option(help=STYLE_HELP)] = None,
    quality: Annotated[
        Quality | None,
        typer.Option(
            help="Translation model: fast (Hy-MT3-1.8B) or best (Hy-MT3-7B; on a 2 GB GPU it runs partly on "
            "the CPU, several times slower). Default: the hardware profile's choice."
        ),
    ] = None,
) -> None:
    """Translate whole videos: subtitles (.srt) and/or a voice-over track, muxed into .mkv."""
    style = style or get_settings().style
    from livetrans.application.batch.discover import find_videos, parse_selection
    from livetrans.application.batch.engines import Engines, check_speech_supported
    from livetrans.application.batch.job import BatchOptions, plan_video, run_video

    outputs = _outputs(to)
    terms = _glossary(glossary) if glossary else {}
    if "speech" in outputs:
        check_speech_supported(target)
    prof = with_quality(get_profile(profile), quality)
    videos = find_videos(inputs, recursive=recursive)
    if not videos:
        raise LivetransError("No video files found.")
    table = Table("#", "video", box=None)
    for i, v in enumerate(videos, 1):
        table.add_row(str(i), str(v))
    console.print(table)
    spec = typer.prompt(_("Choose videos (e.g. 1,3-5 or all)"), default="all") if pick else select
    try:
        idx = parse_selection(spec or "all", len(videos))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    out = _results_folder(out, [videos[i] for i in idx])
    opts = BatchOptions(
        to=outputs,
        target=target,
        source=source,
        out_dir=out,
        glossary=terms,
        force=force,
        bilingual=bilingual,
        mux=mux,
        scene_detect=scene_detect,
        style=style,
    )
    console.print(
        "\n"
        + _("Profile [bold]{profile}[/] · into {lang} · style {style} · outputs: {outputs}").format(
            profile=prof.name, lang=target.value, style=style.value, outputs=", ".join(sorted(outputs))
        )
        + "\n"
        + (_("Results go to {folder}").format(folder=out) if out else _("Results go next to each video"))
        + "\n"
    )
    plans, total = [], 0.0
    for i in idx:
        try:
            plan = plan_video(videos[i], opts, prof)
        except LivetransError as exc:
            console.print(
                "  " + _("[yellow]Skipped[/] {name}: {error}").format(name=videos[i].name, error=exc)
            )
            continue
        plans.append(plan)
        total += plan.est_s
        console.print(plan.describe())
    console.print("\n" + _("Rough total: ~{m:.0f} min for {n} videos.").format(m=total / 60, n=len(plans)))
    if dry_run or not plans:
        return
    failed: list[str] = []

    async def run_all(engines: Engines) -> None:
        # one event loop for every video: the model clients keep connections bound to it
        for n, plan in enumerate(plans, 1):
            console.rule(f"[{n}/{len(plans)}] {plan.video.name}")
            try:
                produced = await run_video(plan, opts, engines, log=console.print)
            except LivetransError as exc:
                failed.append(plan.video.name)
                console.print("  " + _("[red]Error:[/] {error}").format(error=exc))
                continue
            for kind, path in produced.items():
                console.print(f"  {kind}: {path}")

    with Engines(prof, download, get_settings().models_dir.parent / "logs", style=style) as engines:
        asyncio.run(run_all(engines))
    if failed:
        console.print(_("[red]Not finished:[/] {names}").format(names=", ".join(failed)))
        raise typer.Exit(1)


# ------------------------------------------------------------------------- preferences
@app.command()
def config(
    ui_language: Annotated[
        str | None, typer.Option("--ui-language", help="Language of the app: en or vi.")
    ] = None,
    style: Annotated[Style | None, typer.Option(help="Default translation style. " + STYLE_HELP)] = None,
    batch_out: Annotated[
        str | None,
        typer.Option(help='Folder for batch results; "" = next to each video again.'),
    ] = None,
) -> None:
    """Show or change saved preferences (the UI changes them too)."""
    if ui_language is not None and ui_language not in LANGUAGES:
        raise typer.BadParameter(f"use one of: {', '.join(LANGUAGES)}")
    changes: dict[str, object] = {
        k: v for k, v in {"ui_language": ui_language, "style": style}.items() if v is not None
    }
    if batch_out is not None:
        folder = Path(batch_out).expanduser().resolve() if batch_out.strip() else None
        if folder and folder.exists() and not folder.is_dir():
            raise typer.BadParameter(f"{folder} is a file, not a folder")
        changes["batch_out_dir"] = folder
    s = save_preferences(**changes) if changes else get_settings()
    console.print(
        f"ui_language = {s.ui_language}\nstyle = {s.style.value}\n"
        f"batch_out = {s.batch_out_dir or '(next to each video)'}"
    )


# ------------------------------------------------------------------------- inspection
@app.command()
def models() -> None:
    """List candidate models, sizes and licenses."""
    table = Table("name", "stage", "MB", "license", "repo", "note")
    for c in CANDIDATES.values():
        table.add_row(c.name, c.stage, str(c.size_mb), c.license, c.repo, c.note)
    console.print(table)


@app.command()
def profiles() -> None:
    """Show what this machine has, the profile sized to it, and every base profile."""
    from livetrans.config.hardware import detect

    console.print(f"This machine: {detect().describe()}")
    console.print_json(get_profile().model_dump_json())
    for p in PROFILES.values():
        console.print(f"\nBase profile {p.name}:")
        console.print_json(p.model_dump_json())


@app.command()
def demo(token_delay_ms: Annotated[float, typer.Option(help="Simulated time per token.")] = 30) -> None:
    """Run the pipeline with model-free fakes and print per-stage latency."""
    from livetrans.application.live.pipeline import Pipeline
    from livetrans.testing.fakes import ConsoleSink, FakeTranslator, ScriptedSubtitles

    lines = [
        "Where were you last night?",
        "I told you, I was at work.",
        "Don't lie to me.",
        "Where were you last night?",
    ]
    pipe = Pipeline(FakeTranslator(token_delay_ms / 1000), Lang.VI, text_sinks=[ConsoleSink()])
    asyncio.run(pipe.run_subtitles(ScriptedSubtitles(lines, interval_s=0.2)))
    console.print(pipe.latency.report())


# ------------------------------------------------------------------------------ bench
def _bench_out(out: Path | None) -> Path:
    import time

    return out or ROOT / "bench_results" / f"{time.strftime('%Y%m%d-%H%M')}-{sys.platform}"


def _names(value: str, stage: str) -> list[str]:
    names = [n.strip() for n in value.split(",") if n.strip()]
    bad = [n for n in names if n not in CANDIDATES or CANDIDATES[n].stage != stage]
    if bad:
        ok = ", ".join(k for k, c in CANDIDATES.items() if c.stage == stage)
        raise typer.BadParameter(f"unknown {stage} model(s) {bad}; choose from: {ok}")
    return names


@bench_app.command("mt")
def bench_mt(
    models: str,
    data: Path = BENCH_DATA / "mt_dialogue.jsonl",
    no_context: bool = False,
    draft: Annotated[str | None, typer.Option(help="Speculative decoding with this draft model.")] = None,
    speculation: Annotated[str | None, typer.Option(help="Draft-free llama.cpp --spec-type.")] = None,
    out: Path | None = None,
    download: bool = False,
) -> None:
    """Translation latency + quality (comma-separated model names)."""
    from livetrans.application.bench import report, runners

    dest = _bench_out(out)
    for name in _names(models, "mt"):
        runners.run_mt(
            name, data, dest, download, use_context=not no_context, draft=draft, speculation=speculation
        )
    console.print(report.write_report(dest).read_text(encoding="utf-8"))


@bench_app.command("stt")
def bench_stt(
    models: str,
    clips: Path = BENCH_DATA / "stt_clips.jsonl",
    isolate: bool = False,
    device: Annotated[str | None, typer.Option(help="e.g. cpu, to approximate a GPU-less laptop.")] = None,
    detect: Annotated[bool, typer.Option(help="Let the model detect the language, like live mode.")] = False,
    out: Path | None = None,
    download: bool = False,
) -> None:
    """Speech recognition accuracy + speed on your own clips."""
    from livetrans.application.bench import report, runners

    dest = _bench_out(out)
    for name in _names(models, "stt"):
        runners.run_stt(name, clips, dest, download, isolate=isolate, device=device, detect=detect)
    console.print(report.write_report(dest).read_text(encoding="utf-8"))


@bench_app.command("subs")
def bench_subs(
    folder: Annotated[Path, typer.Argument(help="Output of bench/tools/make_action_test.py.")],
    profile: Annotated[str | None, typer.Option(help="Hardware profile (default by OS).")] = None,
    download: bool = False,
) -> None:
    """Batch speech recognition and subtitle timing against a known script: lines caught (short, quiet,
    fast), start error, cues lingering after the speech, and cues with no speech under them."""
    import time

    from livetrans.adapters.vad.silero import SileroVad
    from livetrans.application.batch.engines import Engines
    from livetrans.application.batch.transcribe import decide_language, find_speech, recognize
    from livetrans.application.bench.subtitles import score
    from livetrans.domain.speech_timing import finish_timing

    prof = get_profile(profile)
    cols = (
        "file",
        "model",
        "language",
        "caught",
        "short",
        "quiet",
        "start error",
        "lingering",
        "phantom",
        "time",
    )
    table = Table(*cols)
    with Engines(prof, download, get_settings().models_dir.parent / "logs") as engines:
        for truth_path in sorted(folder.glob("*.json")):
            truth = json.loads(truth_path.read_text(encoding="utf-8"))
            wav = str(truth_path.with_suffix(".wav"))
            t0 = time.perf_counter()
            speech = find_speech(wav, SileroVad())  # the same steps as a batch run
            lang = decide_language(wav, speech, engines.transcriber(), {x.value for x in Lang})
            cues = recognize(wav, speech, engines.transcriber(lang), lang)
            s = score(finish_timing(cues), truth, lang or "en").summary()
            kinds = s["by_kind"]
            table.add_row(
                truth_path.stem, engines.transcriber_name or "?", str(lang), s["caught"],
                kinds.get("short", "-"), kinds.get("quiet", "-"), f"{s['start_error_median_s']} s",
                str(s["lingering_cues"]), str(s["phantom_cues"]), f"{time.perf_counter() - t0:.0f} s",
            )  # fmt: skip
    console.print(f"{prof.name} on {folder}")
    console.print(table)


@bench_app.command("tts")
def bench_tts(
    models: str,
    lines: Path = BENCH_DATA / "tts_lines_vi.txt",
    precision: str | None = None,
    out: Path | None = None,
    download: bool = False,
) -> None:
    """Voice-over speed."""
    from livetrans.application.bench import report, runners

    dest = _bench_out(out)
    for name in _names(models, "tts"):
        runners.run_tts(name, lines, dest, download, precision=precision)
    console.print(report.write_report(dest).read_text(encoding="utf-8"))


@bench_app.command("profile")
def bench_profile(name: str, download: bool = False, out: Path | None = None) -> None:
    """Every model of a hardware profile plus its alternatives, each in a fresh process (clean memory)."""
    import subprocess

    from livetrans.application.bench import report

    prof = PROFILES[name]
    dest = _bench_out(out)
    clips = BENCH_DATA / "stt_clips.jsonl"
    jobs = [["mt", m] for m in [prof.mt, *prof.alternatives.get("mt", [])]]
    jobs.append(["mt", prof.mt, "--no-context"])
    if clips.exists():
        stt = dict.fromkeys([prof.stt, prof.batch_stt, *prof.alternatives.get("stt", [])])
        jobs += [["stt", m] for m in stt if sys.platform in CANDIDATES[m].platforms]
    else:
        console.print(f"[yellow]skip STT[/]: add your clips to {clips} (see bench/README.md)")
    jobs.append(["tts", prof.tts["vi"], *(["--precision", prof.tts_precision] if prof.tts_precision else [])])
    failed = []
    for job in jobs:
        console.rule(" ".join(job))
        cmd = [*self_command(), "bench", *job, "--out", str(dest)]
        if subprocess.run([*cmd, *(["--download"] if download else [])], check=False).returncode:
            failed.append(" ".join(job))
    console.print(report.write_report(dest).read_text(encoding="utf-8"))
    if failed:
        console.print("[red]failed:[/] " + "; ".join(failed))


@bench_app.command("live")
def bench_live(
    media: Annotated[
        Path, typer.Argument(help="Video or audio file played in real time as the 'system audio'.")
    ],
    seconds: Annotated[float | None, typer.Option(help="Only the first N seconds.")] = 120,
    target: Lang = Lang.VI,
    partials: Annotated[bool, typer.Option(help="Drafts while speaking (off = previous behaviour).")] = True,
    profile: Annotated[str | None, typer.Option(help="Hardware profile (default by OS).")] = None,
    live_mt: Annotated[str | None, typer.Option(help="Override the live translation model.")] = None,
    partials_every: Annotated[
        float | None, typer.Option(help="Override: transcribe/draft every N s while speaking.")
    ] = None,
    download: bool = False,
) -> None:
    """Live-mode latency on a recording: when does each sentence appear, and how long after speech?"""
    import tempfile

    from livetrans.application.bench.live_bench import run_live_bench, summarize

    prof = get_profile(profile)
    if live_mt:
        prof = prof.model_copy(update={"live_mt": live_mt})
    if partials_every:
        prof = prof.model_copy(update={"live_partials_s": partials_every})
    with tempfile.TemporaryDirectory() as tmp:
        audio = media
        if media.suffix.lower() not in (".wav", ".flac"):
            from livetrans.adapters.media.ffmpeg import extract_audio

            audio = Path(tmp) / "audio.wav"
            extract_audio(media, audio)
        lines = asyncio.run(
            run_live_bench(
                audio,
                prof,
                target=target,
                allow_download=download,
                log_dir=get_settings().models_dir.parent / "logs",
                seconds=seconds,
                partials=partials,
            )
        )
    table = Table(
        "#", "speech (s)", "first text", "first translation", "final after speech end", "line", box=None
    )
    for x in lines:
        if x.final is None:
            continue
        first = min(v for v in (x.preview, x.draft, x.final) if v is not None) - x.speech_start
        first_vi = min(v for v in (x.draft, x.final_streaming, x.final) if v is not None) - x.speech_start
        table.add_row(
            str(x.id),
            f"{x.speech_end - x.speech_start:.1f}",
            f"{first:.1f}s",
            f"{first_vi:.1f}s",
            f"{x.final - x.speech_end:.1f}s",
            f"{x.text[:40]} → {x.translation[:40]}",
        )
    console.print(table)
    console.print_json(data=summarize(lines))


@bench_app.command("report")
def bench_report(folder: Path) -> None:
    """Rebuild summary.md / mt_review.md for a results folder."""
    from livetrans.application.bench import report

    console.print(report.write_report(folder).read_text(encoding="utf-8"))


def main() -> None:
    for name in ("stdout", "stderr"):  # the windowed Windows build starts without them
        if getattr(sys, name) is None:
            setattr(sys, name, Path(os.devnull).open("w", encoding="utf-8"))  # noqa: SIM115 - lives with the app
    try:
        app()
    except LivetransError as exc:
        console.print(f"[red]error:[/] {exc}")
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
