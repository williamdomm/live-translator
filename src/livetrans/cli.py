"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import time
from pathlib import Path

from .config import PROFILES, detect_profile
from .core.pipeline import Pipeline
from .core.types import Lang
from .models import CANDIDATES
from .plugins.dummy import ConsoleSink, FakeTranslator, ScriptedSubtitles

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "bench" / "data"

DEMO_LINES = [
    "Where were you last night?",
    "I told you, I was at work.",
    "Don't lie to me.",
    "Where were you last night?",  # repeated line -> served from cache
]


async def _demo(token_delay_ms: float) -> None:
    sink = ConsoleSink()
    pipe = Pipeline(FakeTranslator(token_delay_ms / 1000), Lang.VI, text_sinks=[sink])
    await pipe.run_subtitles(ScriptedSubtitles(DEMO_LINES, interval_s=0.2))
    print()
    print(pipe.latency.report())


def _default_out() -> Path:
    return ROOT / "bench_results" / f"{time.strftime('%Y%m%d-%H%M')}-{sys.platform}"


def _names(arg: str, stage: str) -> list[str]:
    names = [n.strip() for n in arg.split(",") if n.strip()]
    for n in names:
        if n not in CANDIDATES or CANDIDATES[n].stage != stage:
            ok = ", ".join(k for k, c in CANDIDATES.items() if c.stage == stage)
            raise SystemExit(f"Unknown {stage} model '{n}'. Choose from: {ok}")
    return names


def _bench(args: argparse.Namespace) -> None:
    from .bench import report, runners

    out = Path(args.out) if getattr(args, "out", None) else _default_out()
    if args.stage == "report":
        print(report.write_report(Path(args.dir)).read_text(encoding="utf-8"))
        return
    if args.stage == "profile":
        _bench_profile(args, out)
        return
    for name in _names(args.models, args.stage):
        if args.stage == "mt":
            runners.run_mt(name, Path(args.data), out, args.download, use_context=not args.no_context)
        elif args.stage == "stt":
            runners.run_stt(name, Path(args.clips), out, args.download, isolate=args.isolate)
        elif args.stage == "tts":
            runners.run_tts(name, Path(args.lines), out, args.download, precision=args.precision)
        print(f"done: {args.stage} {name}")
    report.write_report(out)
    print(f"results: {out}")


def _batch(args: argparse.Namespace) -> None:
    import json

    from .batch.discover import find_videos, parse_selection
    from .batch.engines import Engines, check_speech_supported
    from .batch.job import BatchOptions, plan_video, run_video

    to = frozenset(x.strip() for x in args.to.split(","))
    if not to <= {"text", "speech"}:
        raise SystemExit("--to must be text, speech or text,speech")
    target = Lang(args.target)
    if "speech" in to:
        check_speech_supported(target)
    profile = PROFILES[args.profile or detect_profile()]
    videos = find_videos([Path(p) for p in args.inputs], recursive=not args.no_recursive)
    if not videos:
        raise SystemExit("No video files found.")
    for i, v in enumerate(videos, 1):
        print(f"{i:>3}. {v}")
    spec = args.select
    if args.pick:
        spec = input("Chọn video (vd 1,3-5 hoặc all): ")
    idx = parse_selection(spec or "all", len(videos))
    glossary = json.loads(Path(args.glossary).read_text(encoding="utf-8")) if args.glossary else {}
    opts = BatchOptions(to=to, target=target, source=Lang(args.source) if args.source else None,
                        out_dir=Path(args.out) if args.out else None, glossary=glossary, force=args.force,
                        bilingual=args.bilingual, mux=not args.no_mux)
    plans, total = [], 0.0
    print(f"\nProfile {profile.name} · dịch sang {target.value} · đầu ra: {', '.join(sorted(to))}\n")
    for i in idx:
        try:
            plan = plan_video(videos[i], opts, profile)
        except (ValueError, RuntimeError) as e:
            print(f"  bỏ qua {videos[i].name}: {e}")
            continue
        plans.append(plan)
        total += plan.est_s
        print(plan.describe())
    print(f"\nTổng ước tính thô: ~{total / 60:.0f} phút cho {len(plans)} video.")
    if args.dry_run or not plans:
        return
    failed = []
    log_dir = (Path(args.out) if args.out else ROOT) / "logs"
    with Engines(profile, args.download, log_dir) as engines:
        for n, plan in enumerate(plans, 1):
            print(f"\n[{n}/{len(plans)}] {plan.video.name}")
            try:
                outputs = asyncio.run(run_video(plan, opts, engines))
                for kind, path in outputs.items():
                    print(f"  {kind}: {path}")
            except (ValueError, RuntimeError) as e:
                failed.append(plan.video.name)
                print(f"  LỖI: {e}")
    if failed:
        print("\nKhông xong:", *failed, sep="\n  ")


def _bench_profile(args: argparse.Namespace, out: Path) -> None:
    """Run every model of a profile (and its alternatives), each in a fresh process."""
    from .bench import report

    prof = PROFILES[args.profile]
    base = [sys.executable, "-m", "livetrans.cli", "bench"]
    dl = ["--download"] if args.download else []
    jobs = [["mt", "--models", m] for m in [prof.mt, *prof.alternatives.get("mt", [])]]
    jobs.append(["mt", "--models", prof.mt, "--no-context"])
    clips = DATA / "stt_clips.jsonl"
    if clips.exists():
        stt_models = [prof.stt, *prof.alternatives.get("stt", [])]
        for m in stt_models:
            c = CANDIDATES[m]
            if c.backend == "crispasr":  # GGUF runtime not wired: measure the same weights via transformers
                m = "cohere-nano"
            if sys.platform in c.platforms and ["stt", "--models", m] not in jobs:
                jobs.append(["stt", "--models", m])
        if prof.isolator:
            jobs.append(["stt", "--models", prof.stt, "--isolate"])
    else:
        print(f"skip STT: add your clips to {clips} (see bench/README.md)")
    jobs.append(["tts", "--models", prof.tts["vi"]]
                + (["--precision", prof.tts_precision] if prof.tts_precision else []))
    failed = []
    for job in jobs:
        print(">>", " ".join(job))
        if subprocess.run([*base, *job, "--out", str(out), *dl]).returncode != 0:
            failed.append(" ".join(job))
    report.write_report(out)
    print(f"results: {out}")
    if failed:
        print("failed:", *failed, sep="\n  ")


def main() -> None:
    p = argparse.ArgumentParser(prog="livetrans")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="run the pipeline with model-free plugins and print latency")
    d.add_argument("--token-delay-ms", type=float, default=30, help="simulated MT time per token")
    sub.add_parser("profiles", help="list hardware profiles")
    sub.add_parser("models", help="list candidate models and download sizes")

    bt = sub.add_parser("batch", help="translate whole videos: subtitles (.srt) and/or voice-over, muxed into .mkv")
    bt.add_argument("inputs", nargs="+", help="video files and/or folders")
    bt.add_argument("--to", default="text", help="text, speech or text,speech")
    bt.add_argument("--target", default="vi", choices=[l.value for l in Lang])
    bt.add_argument("--source", choices=[l.value for l in Lang], help="source language (default: detect)")
    bt.add_argument("--select", help="which videos from the list, e.g. 1,3-5 (default: all)")
    bt.add_argument("--pick", action="store_true", help="choose videos interactively")
    bt.add_argument("--out", help="output folder (default: next to each video)")
    bt.add_argument("--profile", choices=list(PROFILES), help="default: by operating system")
    bt.add_argument("--glossary", help='JSON file {"source term": "translation"} applied to every video')
    bt.add_argument("--bilingual", action="store_true", help="put the original line under the translation")
    bt.add_argument("--no-mux", action="store_true", help="do not write the .mkv, only .srt / audio")
    bt.add_argument("--no-recursive", action="store_true", help="do not look into sub-folders")
    bt.add_argument("--force", action="store_true", help="redo everything, ignore cached steps")
    bt.add_argument("--dry-run", action="store_true", help="only show what would be done and a time estimate")
    bt.add_argument("--download", action="store_true", help="allow fetching missing model weights")

    sub.add_parser("live", help="translate what is playing right now (overlay / voice-over)")

    b = sub.add_parser("bench", help="benchmark candidate models on this machine")
    bs = b.add_subparsers(dest="stage", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--out", help="results folder (default bench_results/<time>-<platform>)")
        sp.add_argument("--download", action="store_true", help="allow fetching missing model weights")

    mt = bs.add_parser("mt", help="translation latency + quality")
    mt.add_argument("--models", required=True, help="comma-separated candidate names")
    mt.add_argument("--data", default=str(DATA / "mt_dialogue.jsonl"))
    mt.add_argument("--no-context", action="store_true", help="translate each line without earlier lines")
    common(mt)
    st = bs.add_parser("stt", help="speech recognition accuracy + speed on your clips")
    st.add_argument("--models", required=True)
    st.add_argument("--clips", default=str(DATA / "stt_clips.jsonl"))
    st.add_argument("--isolate", action="store_true", help="run the voice isolator before STT")
    common(st)
    tt = bs.add_parser("tts", help="voice-over speed")
    tt.add_argument("--models", required=True)
    tt.add_argument("--lines", default=str(DATA / "tts_lines_vi.txt"))
    tt.add_argument("--precision", choices=["int8"], help="CPU int8 (needs VNNI)")
    common(tt)
    pr = bs.add_parser("profile", help="run all models of a hardware profile")
    pr.add_argument("profile", choices=list(PROFILES))
    common(pr)
    rp = bs.add_parser("report", help="rebuild summary.md / mt_review.md for a results folder")
    rp.add_argument("dir")

    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to a legacy code page
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = p.parse_args()
    if args.cmd == "batch":
        _batch(args)
    elif args.cmd == "live":
        raise SystemExit("Live mode (system audio / screen subtitles -> overlay) is the next milestone; "
                         "not available yet. Use `livetrans batch` for files.")
    elif args.cmd == "demo":
        asyncio.run(_demo(args.token_delay_ms))
    elif args.cmd == "profiles":
        for prof in PROFILES.values():
            print(prof)
    elif args.cmd == "models":
        for c in CANDIDATES.values():
            print(f"{c.name:<20} {c.stage:<9} {c.size_mb:>6} MB  {c.license:<11} {c.repo}  {c.note}")
    elif args.cmd == "bench":
        _bench(args)


if __name__ == "__main__":
    main()
