"""Orchestrator: wires a source to the translator and to one or more sinks.

The four product modes are just combinations:
    audio    -> text   (STT  -> subtitle)
    audio    -> speech (STT  -> voice-over)
    subtitle -> text   (OCR  -> subtitle)
    subtitle -> speech (OCR  -> voice-over)

Every final line goes: SentenceMerger -> ContextManager.begin -> Translator -> sinks
-> ContextManager.commit -> MemoryWorker (background glossary / summary).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from livetrans.domain.context import ContextManager, MemoryWorker, SentenceMerger
from livetrans.domain.latency import LatencyTracker
from livetrans.domain.ports import AudioSource, SpeechRecognizer, SpeechSink, TextSink, TextSource, Translator
from livetrans.domain.types import Lang, Segment, now

_END = object()


@dataclass
class Pipeline:
    translator: Translator
    target: Lang
    text_sinks: list[TextSink] = field(default_factory=list)
    speech_sinks: list[SpeechSink] = field(default_factory=list)
    context: ContextManager | None = None  # default: ContextManager(target)
    merger: SentenceMerger | None = None  # None = translate fragments as they come
    memory: MemoryWorker | None = None  # None = no background glossary / summary
    stream_partial_mt: bool = True  # push translation tokens to the overlay as they arrive
    latency: LatencyTracker = field(default_factory=LatencyTracker)

    def __post_init__(self) -> None:
        self.ctx: ContextManager = self.context or ContextManager(self.target)
        # OCR re-reads the same line many times; keyed by scene so a line repeated in another
        # scene is translated again with that scene's context.
        self._cache: dict[tuple[int, str], str] = {}

    # ---- entry points -------------------------------------------------
    async def run_audio(self, source: AudioSource, stt: SpeechRecognizer) -> None:
        await self._consume(stt.transcribe(source.stream()))

    async def run_subtitles(self, source: TextSource) -> None:
        await self._consume(source.stream())

    # ---- core loop ----------------------------------------------------
    async def _consume(self, segments: AsyncIterator[Segment]) -> None:
        # Pump the source into a queue so waiting for the merger's deadline never cancels it.
        queue: asyncio.Queue = asyncio.Queue()

        async def pump() -> None:
            try:
                async for s in segments:
                    await queue.put(s)
            finally:
                await queue.put(_END)

        pump_task = asyncio.create_task(pump())
        try:
            while True:
                timeout = None
                if self.merger and self.merger.pending:
                    timeout = max(0.0, self.merger.deadline - now())
                try:
                    seg = await asyncio.wait_for(queue.get(), timeout)
                except TimeoutError:
                    assert self.merger is not None
                    for m in self.merger.flush_due():
                        await self._handle(m)
                    continue
                if seg is _END:
                    break
                if "source" not in seg.marks:  # sources should stamp when the line appeared/ended
                    seg.mark("source")
                if not seg.is_final:
                    continue
                for m in self.merger.push(seg) if self.merger else [seg]:
                    await self._handle(m)
            if self.merger:
                for m in self.merger.flush():
                    await self._handle(m)
        finally:
            await pump_task
            if self.memory:
                await self.memory.drain()

    async def _handle(self, seg: Segment) -> None:
        seg.tgt_lang = self.target
        ctx = self.ctx.begin(seg)
        key = (self.ctx.scene, seg.text)
        cached = self._cache.get(key)
        if cached is not None:
            seg.translation = cached
            seg.mark("mt_first_token")
            seg.mark("mt_done")
        else:
            parts: list[str] = []
            async for piece in self.translator.translate(seg, self.target, ctx):
                if not parts:
                    seg.mark("mt_first_token")
                parts.append(piece)
                if self.stream_partial_mt and self.text_sinks:
                    partial = Segment(
                        seg.id,
                        seg.text,
                        seg.src_lang,
                        "".join(parts),
                        self.target,
                        is_final=False,
                        speaker=seg.speaker,
                    )
                    await asyncio.gather(*(s.show(partial) for s in self.text_sinks))
            seg.translation = "".join(parts).strip()
            seg.mark("mt_done")
            self._cache[key] = seg.translation

        self.ctx.commit(seg)
        if self.memory:
            self.memory.after_commit(seg, self.ctx)
        if self.text_sinks:
            await asyncio.gather(*(s.show(seg) for s in self.text_sinks))
            seg.mark("shown")
        if self.speech_sinks:
            await asyncio.gather(*(s.speak(seg) for s in self.speech_sinks))
            seg.mark("spoken")
        self.latency.record(seg)
