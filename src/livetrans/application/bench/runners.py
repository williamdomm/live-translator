"""One benchmark run = one stage x one candidate, written to <out>/<stage>__<name>.{jsonl,meta.json}.

The CLI runs each candidate in its own process so memory numbers are clean and
backends with conflicting dependencies never share an interpreter.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path

from livetrans.application.bench import hw
from livetrans.application.bench.metrics import chrf, error_units
from livetrans.config.catalog import CANDIDATES, resolve
from livetrans.domain.context import ContextManager, SentenceMerger
from livetrans.domain.ports import Translator
from livetrans.domain.types import Lang, Segment


def load_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("//")
    ]


def _write(out: Path, stem: str, rows: list[dict], meta: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with (out / f"{stem}.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta = {**meta, "hardware": hw.describe()}
    (out / f"{stem}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


# ---- translation -------------------------------------------------------------------
async def mt_rows(
    translator: Translator, lines: Sequence[dict], use_context: bool = True, merge: bool = True
) -> list[dict]:
    """Translate scene by scene the way the live pipeline does: split sentences are merged first,
    and each line sees the scene's earlier lines (the model's own translations) as context."""
    rows: list[dict] = []
    refs: dict[int, str | None] = {}
    ctx = ContextManager(Lang.VI, max_lines=16 if use_context else 0, scene_gap_s=float("inf"))
    merger = SentenceMerger(max_wait_s=float("inf")) if merge else None
    scene = None

    async def translate(seg: Segment, item: dict) -> None:
        pack = ctx.begin(seg)
        t0 = time.perf_counter()
        first = None
        parts: list[str] = []
        async for piece in translator.translate(seg, Lang(item["tgt_lang"]), pack):
            if first is None:
                first = time.perf_counter() - t0
            parts.append(piece)
        total = time.perf_counter() - t0
        seg.translation = "".join(parts).strip()
        ctx.commit(seg)
        ids = seg.parts or (seg.id,)
        ref_parts = [r for i in ids if (r := refs.get(i))]
        ref = " ".join(ref_parts) if len(ref_parts) == len(ids) else None
        rows.append(
            {
                "scene": item.get("scene", ""),
                "src_lang": item["src_lang"],
                "tgt_lang": item["tgt_lang"],
                "text": seg.text,
                "merged": len(ids),
                "ref": ref,
                "hyp": seg.translation,
                "first_ms": round((first or total) * 1000, 1),
                "total_ms": round(total * 1000, 1),
                "chrf": round(chrf(seg.translation, ref), 1) if ref else None,
            }
        )

    pending_item: dict = {}
    for i, item in enumerate(lines):
        if item.get("scene", "") != scene:
            if merger:
                for m in merger.flush():
                    await translate(m, pending_item)
            scene = item.get("scene", "")
            ctx.new_scene()
            ctx.target = Lang(item["tgt_lang"])
        refs[i] = item.get("ref")
        seg = Segment(id=i, text=item["text"], src_lang=Lang(item["src_lang"]), speaker=item.get("speaker"))
        pending_item = item
        for m in merger.push(seg, 0.0) if merger else [seg]:
            await translate(m, item)
    if merger:
        for m in merger.flush():
            await translate(m, pending_item)
    return rows


def run_mt(
    name: str,
    data: Path,
    out: Path,
    allow_download: bool,
    use_context: bool = True,
    *,
    draft: str | None = None,
    speculation: str | None = None,
) -> Path:
    """`draft` / `speculation`: measure speculative decoding (same output quality, fewer slow steps)."""
    from livetrans.adapters.llm.server import LlamaServer
    from livetrans.adapters.llm.translator import LlamaTranslator

    c = CANDIDATES[name]
    path = resolve(c, allow_download)
    lines = load_jsonl(data)
    stem = f"mt__{name}" + ("" if use_context else "__noctx")
    stem += f"__draft-{draft}" if draft else (f"__spec-{speculation}" if speculation else "")
    draft_path = resolve(CANDIDATES[draft], allow_download) if draft else None
    out.mkdir(parents=True, exist_ok=True)
    with LlamaServer(
        path, log_path=out / f"{stem}.server.log", draft_model_path=draft_path, speculation=speculation
    ) as srv:
        tr = LlamaTranslator(srv.base_url, c.prompt)

        async def warm_then_measure() -> list[dict]:
            await mt_rows(tr, lines[:2], use_context)  # warm-up: compile kernels, fill caches
            return await mt_rows(tr, lines, use_context)

        rows = asyncio.run(warm_then_measure())  # one loop: the client's connections belong to it
        meta = {
            "stage": "mt",
            "candidate": name,
            "context": use_context,
            "draft": draft,
            "speculation": speculation,
            "load_s": srv.load_s,
            "server_rss_mb": hw.rss_mb(srv.pid),
        }
    _write(out, stem, rows, meta)
    return out / f"{stem}.jsonl"


# ---- speech recognition --------------------------------------------------------------
def _duration_s(path: str) -> float:
    import soundfile as sf

    return sf.info(path).duration


def run_stt(
    name: str,
    clips_path: Path,
    out: Path,
    allow_download: bool,
    isolate: bool = False,
    *,
    device: str | None = None,
    detect: bool = False,
) -> Path:
    """`device`: e.g. 'cpu' to approximate a GPU-less Windows laptop; `detect`: let the model find the
    language (what live mode does) instead of passing the clip's language."""
    from livetrans.adapters.stt.factory import load

    c = CANDIDATES[name]
    clips = load_jsonl(clips_path)
    base = clips_path.parent
    isolator = None
    if isolate:
        from livetrans.adapters.audio.isolator import InworldIsolator

        iso = CANDIDATES["inworld-isolator"]
        isolator = InworldIsolator(resolve(iso, allow_download))
    t0 = time.perf_counter()
    model = load(c, resolve(c, allow_download), device=device)
    load_s = time.perf_counter() - t0

    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, clip in enumerate(clips):
            audio = str((base / clip["audio"]).resolve())
            iso_stats = None
            if isolator:
                clean = str(Path(tmp) / f"{i}.wav")
                iso_stats = isolator.isolate_file(audio, clean)
                audio = clean
            lang = None if detect else clip.get("lang")
            detected = None
            if hasattr(model, "transcribe_array"):  # the live-mode path: a 16 kHz array in memory
                from livetrans.adapters.stt.whisper import load_audio_16k

                samples = load_audio_16k(audio)
                if i == 0:
                    model.transcribe_array(samples, lang)  # warm-up
                ts = time.perf_counter()
                hyp, detected = model.transcribe_array(samples, lang)
            else:
                if i == 0:
                    model.transcribe_file(audio, lang)  # warm-up
                ts = time.perf_counter()
                hyp = model.transcribe_file(audio, lang)
            took = time.perf_counter() - ts
            dur = _duration_s(audio)
            edits, n = error_units(hyp, clip.get("ref", ""), clip.get("lang") or "en")
            rows.append(
                {
                    "audio": clip["audio"],
                    "lang": clip.get("lang"),
                    "ref": clip.get("ref"),
                    "hyp": hyp,
                    "detected": detected,
                    "audio_s": round(dur, 2),
                    "compute_ms": round(took * 1000, 1),
                    "rtf": round(took / dur, 3) if dur else None,
                    "edits": edits,
                    "ref_units": n,
                    "isolator": iso_stats,
                }
            )
    stem = f"stt__{name}" + ("__isolated" if isolate else "") + (f"__{device}" if device else "")
    stem += "__detect" if detect else ""
    _write(
        out,
        stem,
        rows,
        {"stage": "stt", "candidate": name, "isolated": isolate, "load_s": load_s, "rss_mb": hw.rss_mb()},
    )
    return out / f"{stem}.jsonl"


# ---- voice-over -------------------------------------------------------------------------
def run_tts(
    name: str, lines_path: Path, out: Path, allow_download: bool, precision: str | None = None
) -> Path:
    from livetrans.adapters.tts.vieneu import VieneuSynth

    c = CANDIDATES[name]
    resolve(c, allow_download)
    t0 = time.perf_counter()
    synth = VieneuSynth(precision=precision)
    load_s = time.perf_counter() - t0
    texts = [t.strip() for t in lines_path.read_text(encoding="utf-8").splitlines() if t.strip()]
    synth.synthesize(texts[0])  # warm-up
    rows = []
    for text in texts:
        ts = time.perf_counter()
        audio, first = synth.synthesize(text)
        took = time.perf_counter() - ts
        dur = len(audio) / synth.sample_rate
        rows.append(
            {
                "text": text,
                "audio_s": round(dur, 2),
                "compute_ms": round(took * 1000, 1),
                "first_audio_ms": round(first * 1000, 1) if first is not None else None,
                "rtf": round(took / dur, 3) if dur else None,
            }
        )
    stem = f"tts__{name}" + (f"__{precision}" if precision else "")
    _write(
        out,
        stem,
        rows,
        {"stage": "tts", "candidate": name, "precision": precision, "load_s": load_s, "rss_mb": hw.rss_mb()},
    )
    return out / f"{stem}.jsonl"
