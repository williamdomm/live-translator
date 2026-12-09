"""Live-mode latency on a real recording: play a file in real time through the exact live pipeline
(VAD + Whisper + drafts + translation) and time what a viewer would see for every sentence.

Runs the same on macOS and Windows, without screen-recording permission or an overlay window.
"""

from __future__ import annotations

import statistics
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

from livetrans.adapters.capture.file_source import FileAudioSource
from livetrans.application.live.pipeline import Pipeline
from livetrans.application.live.session import make_segmenter, make_translators
from livetrans.config.profiles import Profile
from livetrans.domain.context import ContextManager, SentenceMerger
from livetrans.domain.types import Lang, Segment, now


@dataclass
class LineTiming:
    id: int
    speech_start: float = 0.0
    speech_end: float = 0.0
    preview: float | None = None  # first original text on screen
    draft: float | None = None  # first draft translation on screen
    final: float | None = None  # final translation complete on screen
    final_streaming: float | None = None  # first words of the final translation on screen
    text: str = ""
    translation: str = ""


@dataclass
class RecorderSink:
    """TextSink that timestamps every update per sentence instead of drawing it."""

    lines: dict[int, LineTiming] = field(default_factory=dict)

    async def show(self, seg: Segment) -> None:
        t = now()
        line = self.lines.setdefault(seg.id, LineTiming(seg.id))
        if seg.is_final:
            line.final = t
            line.speech_start = seg.marks.get("speech_start", seg.marks.get("source", t))
            line.speech_end = seg.marks.get("source", t)
            line.text, line.translation = seg.text, seg.translation or ""
        elif seg.translation is None:
            line.preview = line.preview or t
        elif seg.draft:
            line.draft = line.draft or t
        else:  # final translation still streaming in
            line.final_streaming = line.final_streaming or t


def summarize(lines: list[LineTiming]) -> dict[str, float | None]:
    done = [x for x in lines if x.final is not None]

    def p50(values: list[float]) -> float | None:
        return round(statistics.median(values), 2) if values else None

    first_seen = [
        min(v for v in (x.preview, x.draft, x.final) if v is not None) - x.speech_start for x in done
    ]
    first_vi = [
        min(v for v in (x.draft, x.final_streaming, x.final) if v is not None) - x.speech_start for x in done
    ]
    return {
        "lines": len(done),
        "speech_s_p50": p50([x.speech_end - x.speech_start for x in done]),
        "first_text_after_speech_start_s_p50": p50(first_seen),
        "first_translation_after_speech_start_s_p50": p50(first_vi),
        "final_after_speech_end_s_p50": p50([x.final - x.speech_end for x in done if x.final]),
        "final_after_speech_end_s_max": max((x.final - x.speech_end for x in done if x.final), default=None),
        "lines_with_drafts": sum(1 for x in done if x.draft is not None),
    }


async def run_live_bench(
    audio: Path,
    profile: Profile,
    *,
    target: Lang,
    allow_download: bool,
    log_dir: Path,
    seconds: float | None = None,
    partials: bool = True,
) -> list[LineTiming]:
    recorder = RecorderSink()
    with ExitStack() as stack:
        translator, draft = make_translators(profile, allow_download, log_dir, stack, drafts=partials)
        segmenter = make_segmenter(profile, allow_download, None, gate=None, partials=partials)
        lo, hi = profile.context_lines
        pipe = Pipeline(
            translator,
            target,
            text_sinks=[recorder],
            context=ContextManager(target, min_lines=lo, max_lines=hi),
            merger=SentenceMerger(),
            draft_translator=draft,
        )
        await pipe.run_audio(FileAudioSource(audio, limit_s=seconds), segmenter)
    return sorted(recorder.lines.values(), key=lambda x: x.id)
