"""Turn a results folder into summary.md (numbers) and mt_review.md (side-by-side translations)."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from livetrans.application.bench.metrics import pct


def _load(out: Path) -> list[tuple[str, dict, list[dict]]]:
    runs = []
    for meta_path in sorted(out.glob("*.meta.json")):
        stem = meta_path.name[: -len(".meta.json")]
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        lines = (out / f"{stem}.jsonl").read_text(encoding="utf-8").splitlines()
        rows = [json.loads(line) for line in lines if line]
        runs.append((stem, meta, rows))
    return runs


def _f(x: float | None, nd: int = 0) -> str:
    return "–" if x is None else f"{x:.{nd}f}"


def summarize(out: Path) -> str:
    runs = _load(out)
    md = [f"# Benchmark: {out.name}", ""]
    if runs:
        hwinfo = runs[0][1].get("hardware", {})
        md += [
            f"Machine: {hwinfo.get('chip')} · RAM {hwinfo.get('ram_gb')} GB · {hwinfo.get('platform')}"
            + (f" · GPU {hwinfo['gpu']}" if hwinfo.get("gpu") else ""),
            "",
        ]

    mt = [r for r in runs if r[1]["stage"] == "mt"]
    if mt:
        md += [
            "## Translation (MT)",
            "",
            "| run | first token p50/p90 (ms) | full line p50/p90 (ms) | chrF | load (s) | server RSS (MB) |",
            "|---|---|---|---|---|---|",
        ]
        for stem, meta, rows in mt:
            first = [r["first_ms"] for r in rows]
            total = [r["total_ms"] for r in rows]
            scores = [r["chrf"] for r in rows if r["chrf"] is not None]
            md.append(
                f"| {stem} | {_f(pct(first, 0.5))} / {_f(pct(first, 0.9))} | {_f(pct(total, 0.5))} / "
                f"{_f(pct(total, 0.9))} | {_f(statistics.fmean(scores) if scores else None, 1)} | "
                f"{_f(meta.get('load_s'), 1)} | {_f(meta.get('server_rss_mb'))} |"
            )
        md += [
            "",
            "chrF compares against a single reference translation; judge naturalness with `mt_review.md`.",
            "",
        ]

    stt = [r for r in runs if r[1]["stage"] == "stt"]
    if stt:
        md += [
            "## Speech recognition (STT)",
            "",
            "| run | lang | WER/CER | compute/clip p50 (ms) | RTF p50 | isolator RTF / worst block (ms) |",
            "|---|---|---|---|---|---|",
        ]
        for stem, _meta, rows in stt:
            for lang in sorted({r["lang"] or "?" for r in rows}):
                rs = [r for r in rows if (r["lang"] or "?") == lang]
                n = sum(r["ref_units"] for r in rs)
                err = 100 * sum(r["edits"] for r in rs) / n if n else None
                iso = [r["isolator"] for r in rs if r.get("isolator")]
                iso_s = (
                    f"{statistics.fmean(i['rtf'] for i in iso):.2f} / "
                    f"{max(i['worst_block_ms'] for i in iso):.1f}"
                    if iso
                    else "–"
                )
                md.append(
                    f"| {stem} | {lang} | {_f(err, 1)}% | {_f(pct([r['compute_ms'] for r in rs], 0.5))} | "
                    f"{_f(pct([r['rtf'] for r in rs if r['rtf']], 0.5), 2)} | {iso_s} |"
                )
        md += ["", "WER for vi/en, CER for ja/zh. RTF < 1 means faster than real time.", ""]

    tts = [r for r in runs if r[1]["stage"] == "tts"]
    if tts:
        md += [
            "## Voice-over (TTS)",
            "",
            "| run | first audio p50 (ms) | RTF p50 | load (s) |",
            "|---|---|---|---|",
        ]
        for stem, meta, rows in tts:
            md.append(
                f"| {stem} | {_f(pct([r['first_audio_ms'] for r in rows if r['first_audio_ms']], 0.5))} | "
                f"{_f(pct([r['rtf'] for r in rows if r['rtf']], 0.5), 3)} | {_f(meta.get('load_s'), 1)} |"
            )
        md.append("")
    return "\n".join(md)


def review_sheet(out: Path) -> str | None:
    mt = [(stem, rows) for stem, meta, rows in _load(out) if meta["stage"] == "mt"]
    if not mt:
        return None
    md = [
        "# Translation review",
        "",
        "Mark the most natural translation of each line; check that forms of address stay consistent "
        "within each scene.",
        "",
    ]
    scene = None
    for i, base in enumerate(mt[0][1]):
        if base["scene"] != scene:
            scene = base["scene"]
            md += [f"## {scene} ({base['src_lang']} → {base['tgt_lang']})", ""]
        md.append(f"**{i + 1}. {base['text']}**  ")
        if base.get("ref"):
            md.append(f"- reference: {base['ref']}  ")
        for stem, rows in mt:
            if i < len(rows):
                md.append(f"- `{stem}`: {rows[i]['hyp']}  ")
        md.append("")
    return "\n".join(md)


def write_report(out: Path) -> Path:
    (out / "summary.md").write_text(summarize(out), encoding="utf-8")
    sheet = review_sheet(out)
    if sheet:
        (out / "mt_review.md").write_text(sheet, encoding="utf-8")
    return out / "summary.md"
