"""Plan and run one video: pick the best source, translate, write subtitles / voice-over, mux.

Source preference (best first):
  1. a text subtitle next to the video (movie.en.srt) or inside it (SRT/ASS/WebVTT track)
  2. the audio track -> Whisper with timestamps
Image subtitles (PGS/VobSub) cannot be read yet and fall back to audio.
If subtitles in the target language already exist, they are reused instead of translated.

Every step leaves its result in <out>/<video>.livetrans/, so a re-run continues where it stopped.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from livetrans.adapters.media import ffmpeg as media
from livetrans.adapters.media.subtitles import (
    Cue,
    iso639_2,
    lang_from_tag,
    load_json,
    read_subtitles,
    save_json,
    write_srt,
)
from livetrans.application.batch.discover import sidecar_subtitles
from livetrans.application.batch.translate import merge_cues, translate_cues
from livetrans.config.profiles import Profile
from livetrans.domain.text import detect_lang
from livetrans.domain.types import Lang
from livetrans.errors import MediaError

Log = Callable[[str], None]
Step = Callable[[str, int, int], None]  # (stage, done, total) for progress bars; may raise to cancel


@dataclass
class BatchOptions:
    to: frozenset[str]  # {"text", "speech"}
    target: Lang
    source: Lang | None = None  # None = detect
    out_dir: Path | None = None  # None = next to each video
    glossary: dict[str, str] = field(default_factory=dict)
    force: bool = False  # redo every step, ignore cached results and existing target subs
    bilingual: bool = False  # SRT with the original line under the translation
    mux: bool = True  # also write <video>.<lang>.mkv with the new tracks
    scene_detect: bool = False  # PySceneDetect cuts reset the context (needs the 'scenes' extra)


@dataclass
class Plan:
    video: Path
    info: media.MediaInfo
    source: str  # "sidecar" | "stream" | "audio"
    source_ref: Path | int | None
    source_lang: Lang | None
    existing_target: tuple[str, Path | int] | None = None
    est_lines: int = 0
    est_s: float = 0.0
    notes: list[str] = field(default_factory=list)

    def describe(self) -> str:
        ref = self.source_ref
        src = {
            "sidecar": f"phụ đề kèm theo ({ref.name if isinstance(ref, Path) else ref})",
            "stream": f"phụ đề trong video (track #{self.source_ref})",
            "audio": "âm thanh → nhận dạng giọng nói",
        }[self.source]
        lang = self.source_lang.value if self.source_lang else "tự nhận"
        mins = self.info.duration / 60
        lines = [
            f"{self.video.name}  ({mins:.0f} phút)",
            f"   nguồn: {src}, ngôn ngữ: {lang}",
            f"   ~{self.est_lines} câu, ước tính thô ~{self.est_s / 60:.0f} phút xử lý",
        ]
        return "\n".join(lines + [f"   ! {n}" for n in self.notes])


Candidate = tuple[str, Path | int, Lang | None]  # (kind, path or stream index, language)


def _subtitle_candidates(video: Path, info: media.MediaInfo) -> tuple[list[Candidate], bool]:
    """Text subtitles next to / inside the video, and whether image-only subtitles exist."""
    found: list[Candidate] = []
    for path, tag in sidecar_subtitles(video):
        lang = lang_from_tag(tag)
        if lang is None:
            try:
                lang = detect_lang(" ".join(c.text for c in read_subtitles(path)[:40]))
            except MediaError:
                continue
        found.append(("sidecar", path, lang))
    image_subs = False
    for s in info.of("subtitle"):
        if s.codec in media.TEXT_SUB_CODECS:
            found.append(("stream", s.index, lang_from_tag(s.language)))
        elif s.codec in media.IMAGE_SUB_CODECS:
            image_subs = True
    return found, image_subs


def _estimate(plan: Plan, opts: BatchOptions, profile: Profile) -> None:
    plan.est_lines = max(1, round(plan.info.duration / 3.2))
    if plan.source == "sidecar":
        with contextlib.suppress(MediaError):
            plan.est_lines = len(read_subtitles(Path(str(plan.source_ref))))
    est = plan.info.duration * profile.est_stt_rtf if plan.source == "audio" else 0.0
    if not (plan.existing_target and not opts.force):
        est += plan.est_lines * profile.est_mt_s_per_line
    if "speech" in opts.to:
        est += plan.est_lines * 2.5 * profile.est_tts_rtf
    plan.est_s = est


def plan_video(
    video: Path, opts: BatchOptions, profile: Profile, probe: Callable[[Path], media.MediaInfo] = media.probe
) -> Plan:
    info = probe(video)
    candidates, image_subs = _subtitle_candidates(video, info)
    existing = next(((kind, ref) for kind, ref, lang in candidates if lang is opts.target), None)
    usable = [
        c
        for c in candidates
        if c[2] is not opts.target and (opts.source is None or c[2] in (opts.source, None))
    ]
    usable.sort(key=lambda c: (c[2] is None, c[0] != "sidecar"))  # known language first, then sidecar

    notes = []
    if usable:
        kind, ref, lang = usable[0]
    elif info.of("audio"):
        kind, ref, lang = "audio", None, opts.source
        if image_subs:
            notes.append("phụ đề trong video là dạng ảnh (PGS/VobSub), chưa đọc được → dùng âm thanh")
    else:
        raise MediaError(f"{video.name}: no subtitles and no audio track")
    if existing and not opts.force:
        notes.append(f"đã có phụ đề {opts.target.value}: dùng lại thay vì dịch (thêm --force để dịch lại)")
    if lang is opts.target:
        notes.append("nguồn đã cùng ngôn ngữ đích")
    plan = Plan(video, info, kind, ref, lang, existing, notes=notes)
    _estimate(plan, opts, profile)
    return plan


@dataclass
class _Job:
    """One video's steps; each leaves its result in `work` so a re-run resumes."""

    plan: Plan
    opts: BatchOptions
    engines: Any
    log: Log
    out: Path
    work: Path
    step: Step | None = None

    def _step(self, stage: str, done: int, total: int) -> None:
        if self.step:
            self.step(stage, done, total)

    @property
    def target(self) -> Lang:
        return self.opts.target

    def read_track(self, kind: str, ref: Path | int, name: str) -> list[Cue]:
        if kind == "sidecar":
            assert isinstance(ref, Path)
            return read_subtitles(ref)
        assert isinstance(ref, int)
        srt = self.work / f"{name}.srt"
        media.extract_subtitle(self.plan.video, ref, srt)
        return read_subtitles(srt)

    def source_cues(self) -> list[Cue]:
        plan, src_json = self.plan, self.work / "source.json"
        if src_json.exists() and not self.opts.force:
            cues = load_json(src_json)
            self.log(f"  nguồn: dùng lại {len(cues)} câu đã có")
            return cues
        if plan.source == "audio":
            wav = self.work / "audio16k.wav"
            self.log("  tách âm thanh…")
            media.extract_audio(plan.video, wav)
            self.log("  nhận dạng giọng nói (lâu nhất ở bước này)…")
            segs, detected = self.engines.transcriber().transcribe_segments(
                str(wav), plan.source_lang.value if plan.source_lang else None
            )
            cues = [Cue(a, b, t) for a, b, t in segs]
            if plan.source_lang is None and detected:
                plan.source_lang = lang_from_tag(detected)
        else:
            assert plan.source_ref is not None
            cues = self.read_track(plan.source, plan.source_ref, "source")
        save_json(cues, src_json)
        return cues

    async def translate(self, cues: list[Cue], src_lang: Lang) -> list[Cue]:
        if self.plan.existing_target and not self.opts.force:
            kind, ref = self.plan.existing_target
            reused = [Cue(c.start, c.end, c.text, c.text) for c in self.read_track(kind, ref, "target")]
            self.log(f"  dùng phụ đề {self.target.value} có sẵn ({len(reused)} câu)")
            return reused
        if src_lang is self.target:
            return [Cue(c.start, c.end, c.text, c.text, c.speaker) for c in cues]

        tr_json = self.work / f"translated.{self.target.value}.json"
        merged = merge_cues(cues, src_lang)
        done = load_json(tr_json) if tr_json.exists() and not self.opts.force else []
        if done:
            self.log(f"  tiếp tục dịch từ câu {sum(1 for d in done if d.translation) + 1}/{len(merged)}")
        started, first_new = time.perf_counter(), len(done)

        def progress(rows: list[Cue]) -> None:
            save_json(rows, tr_json)
            if (n_new := len(rows) - first_new) > 0:
                per = (time.perf_counter() - started) / n_new
                left = (len(merged) - len(rows)) * per
                self.log(f"  dịch {len(rows)}/{len(merged)}  (~{per:.1f} s/câu, còn ~{left / 60:.0f} phút)")

        cuts: list[float] = []
        if self.opts.scene_detect:
            from livetrans.adapters.media.scenes import scene_starts

            self.log("  dò chuyển cảnh…")
            cuts = scene_starts(self.plan.video)
        translated = await translate_cues(
            merged,
            src_lang,
            self.target,
            self.engines.translator(),
            context_lines=self.engines.profile.context_lines,
            glossary=self.opts.glossary,
            extractor=self.engines.memory(),
            done=done,
            on_progress=progress,
            scene_starts=cuts,
            on_line=lambda done, total: self._step("translate", done, total),
        )
        save_json(translated, tr_json)
        return translated

    def subtitles(self, translated: list[Cue]) -> Path:
        srt = self.out / f"{self.plan.video.stem}.{self.target.value}.srt"
        write_srt(translated, srt, self.target, self.opts.bilingual)
        self.log(f"  → {srt.name}")
        return srt

    def voice_over(self, translated: list[Cue]) -> Path:
        import soundfile as sf

        from livetrans.application.batch.dub import build_dub

        voice = self.work / f"voiceover.{self.target.value}.m4a"
        if voice.exists() and not self.opts.force:
            self.log("  thuyết minh: dùng lại bản đã có")
            return voice
        synth = self.engines.synth(self.target)
        self.log("  tạo giọng thuyết minh…")
        track, stats = build_dub(
            translated,
            synth,
            self.plan.info.duration,
            media.time_stretch,
            on_line=lambda i, n: self._step("voice-over", i, n),
        )
        dub_wav = self.work / f"dub.{self.target.value}.wav"
        sf.write(dub_wav, track, synth.sample_rate)
        media.mix_voice_over(self.plan.video, dub_wav, voice)
        self.log(
            f"  thuyết minh: {stats.lines} câu, {stats.sped_up} câu phải đọc nhanh hơn "
            f"(tối đa x{stats.max_speed:.2f}), lấn sang câu sau tổng {stats.overflow_s:.1f} s"
        )
        return voice


async def run_video(
    plan: Plan, opts: BatchOptions, engines: Any, log: Log = print, step: Step | None = None
) -> dict[str, Path]:
    out = opts.out_dir or plan.video.parent
    work = out / f"{plan.video.stem}.livetrans"
    work.mkdir(parents=True, exist_ok=True)
    job = _Job(plan, opts, engines, log, out, work, step)
    t0 = time.perf_counter()

    cues = job.source_cues()
    release = getattr(engines, "release_transcriber", None)
    if release:  # never hold Whisper and the translation model in memory at the same time
        release()
    if not cues:
        raise MediaError(f"{plan.video.name}: no dialogue found")
    src_lang = plan.source_lang or detect_lang(" ".join(c.text for c in cues[:60]))
    log(f"  {len(cues)} câu, ngôn ngữ nguồn: {src_lang.value}")
    translated = await job.translate(cues, src_lang)

    outputs: dict[str, Path] = {}
    if "text" in opts.to:
        outputs["srt"] = job.subtitles(translated)
    if "speech" in opts.to:
        outputs["voiceover"] = job.voice_over(translated)
    if opts.mux and outputs:
        mkv = out / f"{plan.video.stem}.{opts.target.value}.mkv"
        media.mux(
            plan.video,
            mkv,
            plan.info,
            srt=outputs.get("srt"),
            audio=outputs.get("voiceover"),
            lang3=iso639_2(opts.target),
        )
        outputs["video"] = mkv
        log(f"  → {mkv.name}")
    log(f"  xong sau {(time.perf_counter() - t0) / 60:.1f} phút")
    return outputs
