"""Plan and run one video: pick the best source, translate, write subtitles / voice-over, mux.

Source preference (best first):
  1. a text subtitle next to the video (movie.en.srt) or inside it (SRT/ASS/WebVTT track)
  2. the audio track -> Whisper with timestamps
Image subtitles (PGS/VobSub) cannot be read yet and fall back to audio.
If subtitles in the target language already exist, they are reused instead of translated.

Every step leaves its result in <out>/<video>.livetrans/, so a re-run continues where it stopped.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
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
from livetrans.application.batch import speeds
from livetrans.application.batch.discover import sidecar_subtitles
from livetrans.application.batch.translate import (
    Sectioner,
    SectionFeed,
    merge_cues,
    translate_cues,
    translate_sections,
)
from livetrans.config.files import write_text
from livetrans.config.profiles import Profile
from livetrans.domain.progress import RateMeter, format_duration
from livetrans.domain.speech_timing import finish_timing
from livetrans.domain.text import detect_lang
from livetrans.domain.types import Lang, Style
from livetrans.errors import MediaError
from livetrans.i18n import _

Log = Callable[[str], None]
Step = Callable[[str, int, int], None]  # (stage, done, total) for progress bars; may raise to cancel
REPORT_EVERY_S = 30.0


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
    style: Style = Style.NATURAL  # must match the Engines' translator; part of the cached step's name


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
    audio_track: int = 0  # the track with the dialogue, counted among the audio tracks

    def describe(self) -> str:
        ref = self.source_ref
        src = {
            "sidecar": _("sidecar subtitles ({name})").format(
                name=ref.name if isinstance(ref, Path) else ref
            ),
            "stream": _("subtitles in the video (track #{n})").format(n=self.source_ref),
            "audio": _("audio → speech recognition"),
        }[self.source]
        lang = self.source_lang.value if self.source_lang else _("detect")
        mins = self.info.duration / 60
        lines = [
            _("{name}  ({m:.0f} min)").format(name=self.video.name, m=mins),
            _("   source: {src}, language: {lang}").format(src=src, lang=lang),
            _("   ~{lines} lines, rough estimate ~{m:.0f} min of processing").format(
                lines=self.est_lines, m=self.est_s / 60
            ),
        ]
        return "\n".join(lines + [f"   ! {n}" for n in self.notes])


Candidate = tuple[str, Path | int, Lang | None]  # (kind, path or stream index, language)


def _subtitle_candidates(video: Path, info: media.MediaInfo) -> tuple[list[Candidate], bool]:
    """Text subtitles next to / inside the video, and whether image-only subtitles exist."""
    found: list[Candidate] = []
    for path, tag in sidecar_subtitles(video):
        if ".forced" in path.stem[len(video.stem) :].lower():
            continue  # only the foreign-language lines of a film, a handful of cues
        lang = lang_from_tag(tag)
        if lang is None:
            try:
                lang = detect_lang(" ".join(c.text for c in read_subtitles(path)[:40]))
            except MediaError:
                continue
        found.append(("sidecar", path, lang))
    image_subs = False
    for s in info.of("subtitle"):
        if s.forced:
            continue
        if s.codec in media.TEXT_SUB_CODECS:
            found.append(("stream", s.index, lang_from_tag(s.language)))
        elif s.codec in media.IMAGE_SUB_CODECS:
            image_subs = True
    return found, image_subs


def _dialogue_track(info: media.MediaInfo, opts: BatchOptions) -> int:
    """The audio track to listen to: in the chosen original language, else the first that is neither a
    commentary nor already in the target language (films often carry a dub first), else the first."""
    tracks = [(i, s, lang_from_tag(s.language)) for i, s in enumerate(info.of("audio"))]
    speech = [t for t in tracks if not t[1].commentary] or tracks
    for wanted in (
        [i for i, _s, lang in speech if opts.source and lang is opts.source],
        [i for i, _s, lang in speech if lang is not opts.target],
    ):
        if wanted:
            return wanted[0]
    return speech[0][0] if speech else 0


def _estimate(plan: Plan, opts: BatchOptions, profile: Profile) -> None:
    plan.est_lines = max(1, round(plan.info.duration / 3.2))
    if plan.source == "sidecar":
        with contextlib.suppress(MediaError):
            plan.est_lines = len(read_subtitles(Path(str(plan.source_ref))))
    rate = speeds.load(profile)  # measured on this machine once it has run a film
    est = 0.0
    if not plan.existing_target or opts.force:
        if plan.source == "audio":
            est = plan.info.duration * rate["stt_rtf"]
        mt = plan.est_lines * rate["mt_s_per_line"]
        overlap = plan.source == "audio" and profile.overlap_stages and not opts.scene_detect
        # side by side, the slower stage sets the pace (plus the last scene, translated after the end)
        est = max(est, mt) * 1.1 if overlap else est + mt
    if "speech" in opts.to:
        est += plan.est_lines * rate["tts_s_per_line"]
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
            notes.append(_("image subtitles in the video (PGS/VobSub) can't be read yet → using the audio"))
    else:
        raise MediaError(f"{video.name}: no subtitles and no audio track")
    if existing and not opts.force:
        notes.append(
            _(
                "{lang} subtitles already exist: reusing them instead of translating "
                "(add --force to translate again)"
            ).format(lang=opts.target.value)
        )
    if lang is opts.target:
        notes.append(_("source is already in the target language"))
    plan = Plan(video, info, kind, ref, lang, existing, notes=notes)
    plan.audio_track = _dialogue_track(info, opts)
    if plan.audio_track:
        notes.append(_("using audio track {n}").format(n=plan.audio_track + 1))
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
    _meters: dict[str, RateMeter] = field(default_factory=dict)
    _logged: dict[str, float] = field(default_factory=dict)

    def _step(self, stage: str, done: int, total: int) -> None:
        if self.step:
            self.step(stage, done, total)

    def _report(self, stage: str, done: float, total: float, *, eta: bool = True) -> None:
        """Progress bar on every unit; a progress line with the time left at most every 30 s."""
        self._step(stage, round(done), round(total))
        meter = self._meters.setdefault(stage, RateMeter())
        meter.update(done)
        now = time.monotonic()
        if done < total and now - self._logged.get(stage, -1e9) < REPORT_EVERY_S:
            return
        self._logged[stage] = now
        text = {
            "speech": _("  recognizing speech: {pct:.0f}%"),
            "translate": _("  translating: {done:.0f}/{total:.0f} lines"),
            "voice-over": _("  voice-over: {done:.0f}/{total:.0f} lines"),
        }[stage].format(pct=100 * done / max(total, 1e-9), done=done, total=total)
        left = meter.eta(total - done) if eta else None  # no estimate while the total still grows
        if left is not None and done < total:
            text += _(" · about {time} left").format(time=format_duration(left))
        self.log(text)

    def _units_per_s(self, stage: str) -> float | None:
        meter = self._meters.get(stage)
        return meter.rate() if meter else None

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

    def _find_speech(self) -> tuple[Path, Any, str | None]:
        """Audio extracted, speech found, and the film's language (given, or detected from the speech)."""
        from livetrans.adapters.vad.silero import SileroVad
        from livetrans.application.batch.transcribe import decide_language, find_speech

        plan = self.plan
        wav = self.work / "audio16k.wav"
        self.log(_("  extracting audio…"))
        media.extract_audio(plan.video, wav, track=plan.audio_track)
        speech = find_speech(str(wav), SileroVad())
        detected = plan.source_lang.value if plan.source_lang else None
        if detected is None and speech.chunks:
            allowed = {lang.value for lang in Lang}
            detected = decide_language(str(wav), speech, self.engines.transcriber(), allowed)
        if plan.source_lang is None and detected:
            plan.source_lang = lang_from_tag(detected)
        return wav, speech, detected

    def _recognize(
        self,
        wav: Path,
        speech: Any,
        detected: str | None,
        on_cues: Callable[[list[Cue]], None] | None = None,
    ) -> list[Cue]:
        from livetrans.application.batch.transcribe import recognize

        self.log(_("  recognizing speech…"))
        started = time.perf_counter()

        def progress(phase: str, done: float, total: float) -> None:
            if phase == "recognize":
                self._report("speech", done, total)

        segs = recognize(
            str(wav),
            speech,
            self.engines.transcriber(detected),
            detected,
            progress,
            on_cues=(lambda found: on_cues([Cue(a, b, t) for a, b, t in found])) if on_cues else None,
        )
        if self.plan.info.duration and on_cues is None:  # shared with translation: not a clean speed
            speeds.record(
                self.engines.profile, "stt_rtf", (time.perf_counter() - started) / self.plan.info.duration
            )
        return [Cue(a, b, t) for a, b, t in segs]

    def can_overlap(self) -> bool:
        """Recognize and translate at once: speech to recognize, a profile with memory for both, and no
        step that needs the whole film first (scene detection) or makes translation unnecessary."""
        plan, opts = self.plan, self.opts
        profile = getattr(self.engines, "profile", None)
        return (
            plan.source == "audio"
            and bool(profile and profile.overlap_stages)
            and not opts.scene_detect
            and not (plan.existing_target and not opts.force)
            and plan.source_lang is not self.target
            and (opts.force or not (self.work / "source.json").exists())
        )

    async def recognize_and_translate(self) -> tuple[list[Cue], list[Cue] | None]:
        """Recognition runs in a worker thread and hands over each stretch of dialogue as soon as a long
        silence ends it; translation works on those stretches meanwhile. On Windows the two use different
        hardware (processor and graphics card), so the film takes about as long as the slower stage.
        Returns the recognized cues, and None for the translation when there is nothing to translate."""
        wav, speech, detected = self._find_speech()
        src = lang_from_tag(detected) if detected else None
        if src is None or src is self.target or not speech.chunks:
            cues = self._recognize(wav, speech, detected)
            save_json(cues, self.work / "source.json")
            return cues, None

        loop = asyncio.get_running_loop()
        feed = SectionFeed()
        sectioner = Sectioner(feed, src)
        stop = threading.Event()

        def hand_over(found: list[Cue]) -> None:
            if stop.is_set():
                raise MediaError("recognition stopped: translation failed")
            loop.call_soon_threadsafe(sectioner.add, found)

        def run() -> list[Cue]:
            try:
                return self._recognize(wav, speech, detected, hand_over)
            finally:
                loop.call_soon_threadsafe(sectioner.close)

        self.engines.transcriber(detected)  # load it here, not inside the thread
        recognition = loop.run_in_executor(None, run)  # starts now, while the translation server loads
        self.log(_("  translating each scene as soon as it is recognized…"))
        tr_json = self._translation_file()
        done = self._saved(tr_json) or []
        profile = self.engines.profile
        try:
            translated = await translate_sections(
                feed,
                src,
                self.target,
                self.engines.translator(),
                context_lines=profile.context_lines,
                glossary=self.opts.glossary,
                extractor=self.engines.memory(),
                done=done,
                on_progress=lambda rows: save_json(rows, tr_json),
                on_line=lambda n, total: self._report("translate", n, total, eta=recognition.done()),
                slots=profile.mt_slots,
            )
        except BaseException:
            stop.set()
            with contextlib.suppress(Exception):
                await recognition  # never leave the recognizer running on models about to be freed
            raise
        cues = await recognition
        save_json(cues, self.work / "source.json")
        save_json(translated, tr_json)
        return cues, translated

    def _translation_file(self) -> Path:
        suffix = "" if self.opts.style is Style.NATURAL else f".{self.opts.style.value}"
        return self.work / f"translated.{self.target.value}{suffix}.json"

    def _saved(self, path: Path) -> list[Cue] | None:
        """A step's result from an earlier run; None when there is none, or it cannot be read (then the step
        runs again rather than failing every time)."""
        if self.opts.force or not path.exists():
            return None
        try:
            return load_json(path)
        except (OSError, ValueError, TypeError):
            self.log(_("  {name} is damaged; doing that step again").format(name=path.name))
            return None

    def source_cues(self) -> list[Cue]:
        plan, src_json = self.plan, self.work / "source.json"
        if (cues := self._saved(src_json)) is not None:
            self.log(_("  source: reusing {n} existing lines").format(n=len(cues)))
            return cues
        if plan.source == "audio":
            wav, speech, detected = self._find_speech()
            cues = self._recognize(wav, speech, detected)
        else:
            assert plan.source_ref is not None
            cues = self.read_track(plan.source, plan.source_ref, "source")
        save_json(cues, src_json)
        return cues

    def discard(self, name: str) -> None:
        """Delete uncompressed audio once it has been used: up to 1 GB for a film. A file still held open
        (Windows) stays until the next run."""
        with contextlib.suppress(OSError):
            (self.work / name).unlink(missing_ok=True)

    def existing_subtitles(self) -> list[Cue] | None:
        """The film's own subtitles in the target language: nothing to recognize or translate then."""
        if not self.plan.existing_target or self.opts.force:
            return None
        kind, ref = self.plan.existing_target
        reused = [Cue(c.start, c.end, c.text, c.text) for c in self.read_track(kind, ref, "target")]
        self.log(
            _("  using existing {lang} subtitles ({n} lines)").format(lang=self.target.value, n=len(reused))
        )
        return reused

    async def translate(self, cues: list[Cue], src_lang: Lang) -> list[Cue]:
        if src_lang is self.target:
            return [Cue(c.start, c.end, c.text, c.text, c.speaker) for c in cues]

        tr_json = self._translation_file()
        merged = merge_cues(cues, src_lang, recognized=self.plan.source == "audio")
        done = self._saved(tr_json) or []
        if done:
            self.log(
                _("  resuming translation at line {i}/{n}").format(
                    i=sum(1 for d in done if d.translation) + 1, n=len(merged)
                )
            )

        def progress(rows: list[Cue]) -> None:
            save_json(rows, tr_json)

        cuts: list[float] = []
        if self.opts.scene_detect:
            from livetrans.adapters.media.scenes import scene_starts

            self.log(_("  detecting scene cuts…"))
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
            on_line=lambda done, total: self._report("translate", done, total),
            slots=self.engines.profile.mt_slots,
        )
        save_json(translated, tr_json)
        if rate := self._units_per_s("translate"):
            speeds.record(self.engines.profile, "mt_s_per_line", 1 / rate)
        return translated

    def subtitles(self, translated: list[Cue]) -> Path:
        srt = self.out / f"{self.plan.video.stem}.{self.target.value}.srt"
        if self._is_reused(srt):  # the viewer's own file: styling and line breaks stay as they are
            return srt
        cues = translated
        if self.plan.source == "audio":  # existing subtitle files keep their own (human) timing
            shown = [
                (c.start, c.end, (c.translation or c.text) + (f"\n{c.text}" if self.opts.bilingual else ""))
                for c in translated
            ]
            cues = [
                replace(c, start=a, end=b)
                for c, (a, b, _) in zip(translated, finish_timing(shown), strict=True)
            ]
        write_srt(cues, srt, self.target, self.opts.bilingual)
        self.log(f"  → {srt.name}")
        return srt

    def _is_reused(self, srt: Path) -> bool:
        existing = None if self.opts.force else self.plan.existing_target
        if not existing or existing[0] != "sidecar" or not srt.exists():
            return False
        return Path(str(existing[1])).samefile(srt)

    def for_video(self, srt: Path, cues: list[Cue]) -> Path:
        """The subtitle file to put inside the video: a reused one in another encoding is converted first."""
        try:
            srt.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            converted = self.work / f"existing.{self.target.value}.srt"
            write_srt(cues, converted, self.target)
            return converted
        return srt

    def voice_over(self, translated: list[Cue]) -> Path:
        from livetrans.application.batch.dub import build_dub

        voice = self.work / f"voiceover.{self.target.value}.m4a"
        spoken = json.dumps([(c.start, c.end, c.translation) for c in translated], ensure_ascii=False)
        made_from = self.work / f"voiceover.{self.target.value}.sha256"
        fingerprint = hashlib.sha256(f"{self.plan.audio_track} {spoken}".encode()).hexdigest()
        unchanged = made_from.exists() and made_from.read_text(encoding="utf-8") == fingerprint
        if voice.exists() and unchanged and not self.opts.force:
            self.log(_("  voice-over: reusing the existing one"))
            return voice
        synth = self.engines.synth(self.target)
        self.log(_("  generating the voice-over…"))
        dub_wav = self.work / f"dub.{self.target.value}.wav"
        stats = build_dub(
            translated,
            synth,
            self.plan.info.duration,
            media.time_stretch,
            dub_wav,
            on_line=lambda i, n: self._report("voice-over", i, n),
        )
        media.mix_voice_over(self.plan.video, dub_wav, voice, self.plan.audio_track)
        write_text(made_from, fingerprint)
        self.discard(dub_wav.name)
        if rate := self._units_per_s("voice-over"):
            speeds.record(self.engines.profile, "tts_s_per_line", 1 / rate)
        self.log(
            _(
                "  voice-over: {lines} lines, {fast} read faster (up to x{speed:.2f}), "
                "{over:.1f} s spilling into the next line in total"
            ).format(lines=stats.lines, fast=stats.sped_up, speed=stats.max_speed, over=stats.overflow_s)
        )
        return voice


def clashing_names(videos: list[Path]) -> list[str]:
    """Video names that would overwrite each other when results go to one shared folder."""
    seen: dict[str, Path] = {}
    clashes: list[str] = []
    for v in videos:
        key = v.stem.casefold()  # Windows and macOS file names ignore case
        if key in seen and seen[key] != v and v.stem not in clashes:
            clashes.append(v.stem)
        seen.setdefault(key, v)
    return clashes


async def run_video(
    plan: Plan, opts: BatchOptions, engines: Any, log: Log = print, step: Step | None = None
) -> dict[str, Path]:
    out = opts.out_dir or plan.video.parent
    work = out / f"{plan.video.stem}.livetrans"
    try:  # before any long work: a film on a read-only drive or a network share without write access
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=work):
            pass
    except OSError as exc:
        raise MediaError(
            _("cannot save results in {folder} ({error}); choose another results folder").format(
                folder=out, error=exc.strerror or exc
            )
        ) from exc
    job = _Job(plan, opts, engines, log, out, work, step)
    t0 = time.perf_counter()

    ready = job.existing_subtitles()
    if ready is not None:
        cues = ready
    elif job.can_overlap():
        cues, ready = await job.recognize_and_translate()
    else:
        cues = job.source_cues()
    job.discard("audio16k.wav")
    release = getattr(engines, "release_transcriber", None)
    if release:  # recognition is over: free its memory before anything else loads
        release()
    if not cues:
        raise MediaError(f"{plan.video.name}: no dialogue found")
    if not plan.existing_target or opts.force:
        src_lang = plan.source_lang or detect_lang(" ".join(c.text for c in cues[:60]))
        log(_("  {n} lines, source language: {lang}").format(n=len(cues), lang=src_lang.value))
    translated = ready if ready is not None else await job.translate(cues, src_lang)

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
            srt=job.for_video(outputs["srt"], translated) if "srt" in outputs else None,
            audio=outputs.get("voiceover"),
            lang3=iso639_2(opts.target),
        )
        outputs["video"] = mkv
        log(f"  → {mkv.name}")
    log(_("  done in {m:.1f} min").format(m=(time.perf_counter() - t0) / 60))
    return outputs
