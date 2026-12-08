"""Plan and run one video: pick the best source, translate, write subtitles / voice-over, mux.

Source preference (best first):
  1. a text subtitle next to the video (movie.en.srt) or inside it (SRT/ASS/WebVTT track)
  2. the audio track -> Whisper with timestamps
Image subtitles (PGS/VobSub) cannot be read yet and fall back to audio.
If subtitles in the target language already exist, they are reused instead of translated.

Every step leaves its result in <out>/<video>.livetrans/, so a re-run continues where it stopped.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Profile
from ..core.types import Lang
from . import media
from .discover import sidecar_subtitles
from .subtitles import (Cue, detect_lang, iso639_2, lang_from_tag, load_json, read_srt, save_json,
                        write_srt)
from .translate import merge_cues, translate_cues

Log = Callable[[str], None]


@dataclass
class BatchOptions:
    to: frozenset[str]                 # {"text", "speech"}
    target: Lang
    source: Lang | None = None         # None = detect
    out_dir: Path | None = None        # None = next to each video
    glossary: dict[str, str] = field(default_factory=dict)
    force: bool = False                # redo every step, ignore cached results and existing target subs
    bilingual: bool = False            # SRT with the original line under the translation
    mux: bool = True                   # also write <video>.<lang>.mkv with the new tracks


@dataclass
class Plan:
    video: Path
    info: media.MediaInfo
    source: str                        # "sidecar" | "stream" | "audio"
    source_ref: Path | int | None
    source_lang: Lang | None
    existing_target: tuple[str, Path | int] | None = None
    est_lines: int = 0
    est_s: float = 0.0
    notes: list[str] = field(default_factory=list)

    def describe(self) -> str:
        src = {"sidecar": f"phụ đề kèm theo ({Path(self.source_ref).name})",
               "stream": f"phụ đề trong video (track #{self.source_ref})",
               "audio": "âm thanh → nhận dạng giọng nói"}[self.source]
        lang = self.source_lang.value if self.source_lang else "tự nhận"
        mins = self.info.duration / 60
        lines = [f"{self.video.name}  ({mins:.0f} phút)", f"   nguồn: {src}, ngôn ngữ: {lang}",
                 f"   ~{self.est_lines} câu, ước tính thô ~{self.est_s / 60:.0f} phút xử lý"]
        return "\n".join(lines + [f"   ! {n}" for n in self.notes])


def plan_video(video: Path, opts: BatchOptions, profile: Profile,
               probe: Callable[[Path], media.MediaInfo] = media.probe) -> Plan:
    info = probe(video)
    candidates: list[tuple[str, Path | int, Lang | None]] = []
    for path, tag in sidecar_subtitles(video):
        lang = lang_from_tag(tag)
        if lang is None:
            try:
                lang = detect_lang(" ".join(c.text for c in read_srt(path)[:40]))
            except ValueError:
                continue
        candidates.append(("sidecar", path, lang))
    image_subs = False
    for s in info.of("subtitle"):
        if s.codec in media.TEXT_SUB_CODECS:
            candidates.append(("stream", s.index, lang_from_tag(s.language)))
        elif s.codec in media.IMAGE_SUB_CODECS:
            image_subs = True

    existing = next(((k, r) for k, r, l in candidates if l is opts.target), None)
    usable = [(k, r, l) for k, r, l in candidates
              if l is not opts.target and (opts.source is None or l in (opts.source, None))]
    usable.sort(key=lambda x: (x[2] is None, x[0] != "sidecar"))  # known language first, then sidecar

    notes = []
    if usable:
        kind, ref, lang = usable[0]
    elif info.of("audio"):
        kind, ref, lang = "audio", None, opts.source
        if image_subs:
            notes.append("phụ đề trong video là dạng ảnh (PGS/VobSub), chưa đọc được → dùng âm thanh")
    else:
        raise ValueError(f"{video.name}: no subtitles and no audio track")
    if existing and not opts.force:
        notes.append(f"đã có phụ đề {opts.target.value}: dùng lại thay vì dịch (thêm --force để dịch lại)")
    if lang is opts.target:
        notes.append("nguồn đã cùng ngôn ngữ đích")

    est_lines = max(1, round(info.duration / 3.2))
    if kind == "sidecar":
        try:
            est_lines = len(read_srt(Path(ref)))
        except ValueError:
            pass
    est = 0.0
    if kind == "audio":
        est += info.duration * profile.est_stt_rtf
    if not (existing and not opts.force):
        est += est_lines * profile.est_mt_s_per_line
    if "speech" in opts.to:
        est += est_lines * 2.5 * profile.est_tts_rtf
    return Plan(video, info, kind, ref, lang, existing, est_lines, est, notes)


def _work_dir(plan: Plan, opts: BatchOptions) -> tuple[Path, Path]:
    out = opts.out_dir or plan.video.parent
    work = out / f"{plan.video.stem}.livetrans"
    work.mkdir(parents=True, exist_ok=True)
    return out, work


def _read_track(plan: Plan, kind: str, ref: Path | int, work: Path, name: str) -> list[Cue]:
    if kind == "sidecar":
        return read_srt(Path(ref))
    srt = work / f"{name}.srt"
    media.extract_subtitle(plan.video, int(ref), srt)
    return read_srt(srt)


async def run_video(plan: Plan, opts: BatchOptions, engines, log: Log = print) -> dict[str, Path]:
    out, work = _work_dir(plan, opts)
    target = opts.target
    outputs: dict[str, Path] = {}
    t0 = time.perf_counter()

    # 1. source lines --------------------------------------------------------------------
    src_json = work / "source.json"
    if src_json.exists() and not opts.force:
        cues = load_json(src_json)
        log(f"  nguồn: dùng lại {len(cues)} câu đã có")
    elif plan.source == "audio":
        wav = work / "audio16k.wav"
        log("  tách âm thanh…")
        media.extract_audio(plan.video, wav)
        log("  nhận dạng giọng nói (lâu nhất ở bước này)…")
        segs, detected = engines.transcriber().transcribe_segments(
            str(wav), plan.source_lang.value if plan.source_lang else None)
        cues = [Cue(a, b, t) for a, b, t in segs]
        if plan.source_lang is None and detected:
            plan.source_lang = lang_from_tag(detected)
        save_json(cues, src_json)
    else:
        cues = _read_track(plan, plan.source, plan.source_ref, work, "source")
        save_json(cues, src_json)
    if not cues:
        raise ValueError(f"{plan.video.name}: no dialogue found")
    src_lang = plan.source_lang or detect_lang(" ".join(c.text for c in cues[:60]))
    log(f"  {len(cues)} câu, ngôn ngữ nguồn: {src_lang.value}")

    # 2. translation ---------------------------------------------------------------------
    tr_json = work / f"translated.{target.value}.json"
    if plan.existing_target and not opts.force:
        kind, ref = plan.existing_target
        translated = [Cue(c.start, c.end, c.text, c.text) for c in _read_track(plan, kind, ref, work, "target")]
        log(f"  dùng phụ đề {target.value} có sẵn ({len(translated)} câu)")
    elif src_lang is target:
        translated = [Cue(c.start, c.end, c.text, c.text, c.speaker) for c in cues]
    else:
        merged = merge_cues(cues, src_lang)
        done = load_json(tr_json) if tr_json.exists() and not opts.force else []
        if done:
            log(f"  tiếp tục dịch từ câu {sum(1 for d in done if d.translation) + 1}/{len(merged)}")
        started = time.perf_counter()
        first_new = len(done)

        def progress(rows: list[Cue]) -> None:
            save_json(rows, tr_json)
            n_new = len(rows) - first_new
            if n_new > 0:
                per = (time.perf_counter() - started) / n_new
                left = (len(merged) - len(rows)) * per
                log(f"  dịch {len(rows)}/{len(merged)}  (~{per:.1f} s/câu, còn ~{left / 60:.0f} phút)")

        memory = engines.memory()
        translated = await translate_cues(
            merged, src_lang, target, engines.translator(),
            context_lines=engines.profile.context_lines, glossary=opts.glossary,
            extractor=memory, done=done, on_progress=progress)
        save_json(translated, tr_json)

    # 3. subtitles -----------------------------------------------------------------------
    srt_out = None
    if "text" in opts.to:
        srt_out = out / f"{plan.video.stem}.{target.value}.srt"
        write_srt(translated, srt_out, target, opts.bilingual)
        outputs["srt"] = srt_out
        log(f"  → {srt_out.name}")

    # 4. voice-over ----------------------------------------------------------------------
    audio_out = None
    if "speech" in opts.to:
        import soundfile as sf

        from .dub import build_dub

        voice = work / f"voiceover.{target.value}.m4a"
        if voice.exists() and not opts.force:
            log("  thuyết minh: dùng lại bản đã có")
        else:
            synth = engines.synth(target)
            log("  tạo giọng thuyết minh…")
            track, stats = build_dub(translated, synth, plan.info.duration, media.time_stretch,
                                     on_line=lambda i, n: log(f"  thuyết minh {i}/{n}") if i % 50 == 0 else None)
            dub_wav = work / f"dub.{target.value}.wav"
            sf.write(dub_wav, track, synth.sample_rate)
            media.mix_voice_over(plan.video, dub_wav, voice)
            log(f"  thuyết minh: {stats.lines} câu, {stats.sped_up} câu phải đọc nhanh hơn "
                f"(tối đa x{stats.max_speed:.2f}), lấn sang câu sau tổng {stats.overflow_s:.1f} s")
        audio_out = voice
        outputs["voiceover"] = voice

    # 5. one file with everything --------------------------------------------------------
    if opts.mux and (srt_out or audio_out):
        mkv = out / f"{plan.video.stem}.{target.value}.mkv"
        media.mux(plan.video, mkv, plan.info, srt=srt_out, audio=audio_out, lang3=iso639_2(target))
        outputs["video"] = mkv
        log(f"  → {mkv.name}")
    log(f"  xong sau {(time.perf_counter() - t0) / 60:.1f} phút")
    return outputs
