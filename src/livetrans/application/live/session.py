"""Wire a live session: source (system audio or screen subtitles) -> translation -> overlay / voice-over.

Qt owns the main thread (overlay, region picker); asyncio runs on the same loop through qasync.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import sys
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from livetrans.adapters.llm.server import LlamaServer, stop_all_servers
from livetrans.adapters.llm.translator import LlamaTranslator
from livetrans.application.live.echo import EchoGate
from livetrans.application.live.launcher import when_stdin_closes
from livetrans.application.live.pipeline import Pipeline
from livetrans.config.catalog import CANDIDATES, resolve
from livetrans.config.profiles import Profile, live_model
from livetrans.domain.context import ContextManager, MemoryWorker, SentenceMerger
from livetrans.domain.types import Lang, Style
from livetrans.errors import ModelNotAvailableError, UnsupportedError

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LiveOptions:
    source: Literal["audio", "screen"]
    outputs: frozenset[str]  # {"text", "speech"}
    target: Lang
    source_lang: Lang | None = None
    show_source: bool = False
    allow_download: bool = False
    log_dir: Path = Path("logs")
    style: Style = Style.NATURAL


def _check(opts: LiveOptions) -> None:
    if "speech" in opts.outputs and opts.target is not Lang.VI:
        raise UnsupportedError("live voice-over is available for Vietnamese only (VieNeu-TTS)")
    if not opts.outputs:
        raise UnsupportedError("choose at least one output: text and/or speech")


def run_live(opts: LiveOptions, profile: Profile) -> None:
    _check(opts)
    import qasync
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv)
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)
    with contextlib.suppress(asyncio.CancelledError), ExitStack() as stack, loop:
        session = loop.create_task(_build(opts, profile, stack))
        when_stdin_closes(lambda: _stop(loop, session))
        loop.run_until_complete(session)


def _stop(loop: asyncio.AbstractEventLoop, session: asyncio.Task[None], grace_s: float = 5.0) -> None:
    """End the session from another thread. While a model loads the loop cannot react; after `grace_s` the
    process ends anyway, with its model servers stopped."""
    with contextlib.suppress(RuntimeError):  # the loop has just closed: the session is over
        loop.call_soon_threadsafe(session.cancel)
    time.sleep(grace_s)
    stop_all_servers()
    os._exit(0)


def _screen_source(opts: LiveOptions, profile: Profile) -> Any | None:
    from livetrans.adapters.capture.screen import ScreenGrabber
    from livetrans.adapters.ocr.engines import create as create_ocr
    from livetrans.adapters.overlay.region_picker import pick_region
    from livetrans.application.live.screen_source import ScreenSubtitleSource

    region = pick_region()  # before the overlay appears, so it is not in the way
    if region is None:
        return None
    grabber = ScreenGrabber()
    return ScreenSubtitleSource(
        lambda: grabber.grab(region), create_ocr(profile.ocr, opts.source_lang), lang=opts.source_lang
    )


def make_segmenter(
    profile: Profile,
    allow_download: bool,
    source_lang: Lang | None,
    gate: EchoGate | None,
    partials: bool = True,
) -> Any:
    """VAD + Whisper; partial transcripts while speaking when the profile enables them."""
    from livetrans.adapters.stt.factory import load as load_stt
    from livetrans.adapters.vad.silero import SileroVad
    from livetrans.application.live.segmenter import VadSegmenter

    stt_c = CANDIDATES[profile.stt]
    stt = load_stt(stt_c, resolve(stt_c, allow_download))
    return VadSegmenter(
        SileroVad(),
        stt,
        language=source_lang,
        gate=gate,
        partial_every_s=profile.live_partials_s if partials else None,
    )


def make_translators(
    profile: Profile,
    allow_download: bool,
    log_dir: Path,
    stack: ExitStack,
    drafts: bool = True,
    style: Style = Style.NATURAL,
) -> tuple[LlamaTranslator, LlamaTranslator | None]:
    """Final translator (speculative decoding when the profile has a draft model) and the fast
    translator for drafts of unfinished sentences (its own small server on the Mac; the main 1.8B
    server on Windows)."""
    from livetrans.application.llm_servers import draft_server, translation_server

    mt = CANDIDATES[live_model(profile)]
    main = stack.enter_context(translation_server(profile, allow_download, log_dir, live=True))
    translator = LlamaTranslator(main.base_url, mt.prompt, style=style)
    if not drafts or profile.live_partials_s is None:
        return translator, None
    server = draft_server(profile, allow_download, log_dir)
    if server is None:
        return translator, translator
    assert profile.live_draft_mt is not None
    return translator, LlamaTranslator(
        stack.enter_context(server).base_url, CANDIDATES[profile.live_draft_mt].prompt, style=style
    )


def _server(name: str, opts: LiveOptions, profile: Profile, stack: ExitStack) -> LlamaServer:
    c = CANDIDATES[name]
    opts.log_dir.mkdir(parents=True, exist_ok=True)
    return stack.enter_context(
        LlamaServer(
            resolve(c, opts.allow_download),
            ctx=profile.llm_ctx,
            kv_cache_type=profile.kv_cache_type,
            log_path=opts.log_dir / f"llama-{c.name}.log",
        )
    )


def _memory(opts: LiveOptions, profile: Profile, stack: ExitStack) -> MemoryWorker | None:
    if not profile.memory_llm:
        return None
    from livetrans.adapters.llm.memory import LlamaMemory

    try:
        llm = LlamaMemory(_server(profile.memory_llm, opts, profile, stack).base_url)
    except ModelNotAvailableError as exc:  # optional helper: translate without it
        log.info("optional glossary/summary model not on disk (%s); translating without it", exc)
        return None
    return MemoryWorker(llm, llm)


def _voice_over(opts: LiveOptions, profile: Profile, gate: EchoGate) -> Any:
    from livetrans.adapters.tts.playback import play_blocking
    from livetrans.adapters.tts.vieneu import VieneuSynth
    from livetrans.application.live.speech import VoiceOverSink

    resolve(CANDIDATES[profile.tts["vi"]], opts.allow_download)
    from livetrans.adapters.ducking import system_ducker

    return VoiceOverSink(VieneuSynth(profile.tts_precision), play_blocking, gate=gate, ducker=system_ducker())


async def _build(opts: LiveOptions, profile: Profile, stack: ExitStack) -> None:
    gate = EchoGate()
    text_source = audio_source = segmenter = None
    if opts.source == "screen":
        if (text_source := _screen_source(opts, profile)) is None:
            log.info("no region selected; stopping")
            return
    else:
        from livetrans.adapters.capture.factory import system_audio

        audio_source = system_audio()
        segmenter = make_segmenter(profile, opts.allow_download, opts.source_lang, gate)

    translator, draft = make_translators(
        profile, opts.allow_download, opts.log_dir, stack, drafts=text_source is None, style=opts.style
    )
    text_sinks: list[Any] = []
    if "text" in opts.outputs:
        from livetrans.adapters.overlay.window import OverlaySink, SubtitleOverlay

        window = SubtitleOverlay()
        window.show()
        text_sinks.append(OverlaySink(window, show_source=opts.show_source))
    speech_sinks = [_voice_over(opts, profile, gate)] if "speech" in opts.outputs else []

    lo, hi = profile.context_lines
    pipe = Pipeline(
        translator,
        opts.target,
        text_sinks=text_sinks,
        speech_sinks=speech_sinks,
        context=ContextManager(opts.target, min_lines=lo, max_lines=hi, summary_every=profile.summary_every),
        merger=SentenceMerger(),
        memory=_memory(opts, profile, stack),
        draft_translator=draft,
    )
    log.info(
        "live: %s -> %s (%s); Ctrl+C to stop", opts.source, opts.target.value, ", ".join(sorted(opts.outputs))
    )
    try:
        if text_source is not None:
            await pipe.run_subtitles(text_source)
        else:
            assert audio_source is not None
            assert segmenter is not None
            await pipe.run_audio(audio_source, segmenter)
    finally:
        log.info("latency:\n%s", pipe.latency.report())
