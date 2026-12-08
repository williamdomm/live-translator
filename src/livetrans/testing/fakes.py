"""Model-free plugins for tests and for measuring orchestration overhead."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

from livetrans.domain.context import ContextPack
from livetrans.domain.types import Lang, Segment


class ScriptedSubtitles:
    """Emits fixed lines at a given interval, like subtitles appearing on screen."""

    def __init__(self, lines: Sequence[str], interval_s: float = 0.5, lang: Lang = Lang.EN) -> None:
        self.lines, self.interval_s, self.lang = list(lines), interval_s, lang

    async def stream(self) -> AsyncIterator[Segment]:
        for i, text in enumerate(self.lines):
            await asyncio.sleep(self.interval_s)
            seg = Segment(id=i, text=text, src_lang=self.lang)
            seg.mark("source")
            yield seg


class FakeTranslator:
    """Streams the source text back word by word with a fixed per-token delay."""

    def __init__(self, token_delay_s: float = 0.0) -> None:
        self.token_delay_s = token_delay_s
        self.calls = 0
        self.contexts: list[ContextPack] = []

    async def translate(self, seg: Segment, target: Lang, ctx: ContextPack) -> AsyncIterator[str]:
        self.calls += 1
        self.contexts.append(ctx)
        words = seg.text.split()
        for i, w in enumerate(words):
            await asyncio.sleep(self.token_delay_s)
            yield (" " if i else f"[{target.value}] ") + w


class ConsoleSink:
    def __init__(self, show_partials: bool = False) -> None:
        self.show_partials = show_partials
        self.shown: list[Segment] = []

    async def show(self, seg: Segment) -> None:
        if seg.is_final:
            self.shown.append(seg)
            print(f"#{seg.id}: {seg.translation}")
        elif self.show_partials:
            print(f"  …{seg.translation}")
