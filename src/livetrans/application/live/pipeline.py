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
import contextlib
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from typing import Any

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
    show_source_first: bool = True  # show the recognised/OCR'd original at once, replaced by the translation
    draft_translator: Translator | None = None  # fast model for drafts of sentences still being spoken
    draft_mask_words: int = 2  # hide the last words of a draft: they change most as the sentence goes on
    catch_up: bool = True  # if several finished lines are already waiting, translate them as one
    latency: LatencyTracker = field(default_factory=LatencyTracker)

    def __post_init__(self) -> None:
        self.ctx: ContextManager = self.context or ContextManager(self.target)
        self._draft_task: asyncio.Task[None] | None = None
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
                if seg.is_final:
                    await self._on_final(seg, queue)
                else:
                    await self._on_partial(seg)
            if self.merger:
                for m in self.merger.flush():
                    await self._handle(m)
        finally:
            self._cancel_draft()
            pump_task.cancel()  # still reading when we stop early: the user stopped, or translation failed
            with contextlib.suppress(asyncio.CancelledError):
                await pump_task
            if self.memory:
                await self.memory.drain()

    async def _on_final(self, seg: Segment, queue: asyncio.Queue[Any]) -> None:
        self._cancel_draft()
        if self.catch_up:
            seg = self._catch_up(seg, queue)
        for m in self.merger.push(seg) if self.merger else [seg]:
            await self._handle(m)

    def _catch_up(self, seg: Segment, queue: asyncio.Queue[Any]) -> Segment:
        """Dense dialogue can arrive faster than a line is translated (Hy-MT3-7B on an M1: ~2.8 s per
        line). Translating the backlog one by one makes every later line later still; instead join the
        finished lines already waiting (stale partials are dropped) and translate them in one request."""
        waiting: list[Segment] = []
        leftovers: list[Any] = []
        while not queue.empty():
            item = queue.get_nowait()
            if item is _END:
                leftovers.append(item)
                break
            if item.is_final:
                waiting.append(item)
        for item in leftovers:
            queue.put_nowait(item)
        if not waiting:
            return seg
        lines = [seg, *waiting]
        merged = replace(
            lines[-1],
            text=" ".join(s.text for s in lines),
            parts=tuple(s.id for s in lines),
            marks=dict(lines[-1].marks),
        )
        if "speech_start" in seg.marks:
            merged.marks["speech_start"] = seg.marks["speech_start"]
        return merged

    # ---- sentences still being spoken -----------------------------------
    async def _on_partial(self, seg: Segment) -> None:
        """A growing transcript of the current utterance: show it, and draft a translation in the
        background (a newer partial or the final line cancels a draft that is still running)."""
        if not self.text_sinks:
            return
        seg.tgt_lang = self.target
        if self.show_source_first:
            await self._show(_preview(seg))
            seg.mark("preview")
        if self.draft_translator is not None:
            self._cancel_draft()
            self._draft_task = asyncio.create_task(self._draft(seg))

    async def _draft(self, seg: Segment) -> None:
        assert self.draft_translator is not None
        pack = self.ctx.peek()
        parts = [p async for p in self.draft_translator.translate(seg, self.target, pack)]
        draft = _mask_tail("".join(parts).strip(), self.draft_mask_words)
        if draft:
            shown = Segment(
                seg.id,
                seg.text,
                seg.src_lang,
                draft,
                self.target,
                is_final=False,
                speaker=seg.speaker,
                draft=True,
            )
            await self._show(shown)
            seg.mark("draft")

    def _cancel_draft(self) -> None:
        if self._draft_task is not None and not self._draft_task.done():
            self._draft_task.cancel()
        self._draft_task = None

    async def _show(self, seg: Segment) -> None:
        await asyncio.gather(*(s.show(seg) for s in self.text_sinks))

    # ---- finished lines ---------------------------------------------------
    async def _handle(self, seg: Segment) -> None:
        seg.tgt_lang = self.target
        if self.show_source_first and self.text_sinks:
            await self._show(_preview(seg))
            seg.mark("preview")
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


def _preview(seg: Segment) -> Segment:
    """The original text, not yet translated (translation=None tells sinks to show it as a preview)."""
    return Segment(seg.id, seg.text, seg.src_lang, None, seg.tgt_lang, is_final=False, speaker=seg.speaker)


def _mask_tail(text: str, words: int) -> str:
    parts = text.split()
    if words <= 0:
        return text
    return " ".join(parts[:-words]) + " …" if len(parts) > words else ""
