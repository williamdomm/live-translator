"""Whole-video translation: the future is known, so every line also sees the next lines.

Order of work for one video:
  1. merge cues that split one sentence (the merged cue spans both time ranges);
  2. optional glossary pass over all lines with the memory LLM (names rendered once, reused);
  3. translate line by line with earlier lines + upcoming lines + glossary as context;
  4. save after every few lines so an interrupted run resumes where it stopped.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Protocol

from livetrans.adapters.media.subtitles import Cue
from livetrans.domain.context import ContextManager, SentenceMerger
from livetrans.domain.ports import Translator
from livetrans.domain.types import Lang, Segment

log = logging.getLogger(__name__)


def _drifted(source: str, translation: str) -> bool:
    """A translation far longer than a short source line (counted in characters, so CJK works too)."""
    src = len("".join(source.split()))
    return src <= 15 and len("".join(translation.split())) > max(25, src * 4)


def _copied(source: str, translation: str, earlier: Sequence[Segment]) -> bool:
    """The translation of a different earlier line, repeated word for word (Hy-MT3-1.8B does this)."""
    return any(e.translation == translation and e.text != source for e in earlier)


class BatchTermExtractor(Protocol):
    async def extract_terms_batch(self, lines: Sequence[str], src: Lang, target: Lang) -> dict[str, str]: ...


def merge_cues(
    cues: Sequence[Cue], lang: Lang, max_gap_s: float = 1.2, *, recognized: bool = False
) -> list[Cue]:
    """`recognized`: the cues come from speech recognition, whose commas mark pauses rather than an
    unfinished sentence; a comma then joins only across a pause of at most 0.4 s, and a line the
    recognizer left without any closing punctuation (cut off mid-sentence) across at most 0.8 s."""
    merger = SentenceMerger(
        max_wait_s=max_gap_s,
        weak_wait_s=0.4 if recognized else None,
        bare_wait_s=0.8 if recognized else None,
    )
    out: list[Cue] = []

    def emit(segs: list[Segment]) -> None:
        for s in segs:
            ids = s.parts or (s.id,)
            out.append(Cue(cues[ids[0]].start, cues[ids[-1]].end, s.text, speaker=s.speaker))

    for i, c in enumerate(cues):
        seg = Segment(i, c.text, src_lang=lang, speaker=c.speaker)
        # a held fragment waits from its END; the next cue arrives at its START
        emit(merger.push(seg, c.start, c.end))
    emit(merger.flush())
    return out


SCENE_GAP_S = 10.0  # a longer silence starts a new scene: earlier lines stop being context


def split_sections(
    cues: Sequence[Cue], *, gap_s: float = SCENE_GAP_S, cuts: Sequence[float] = (), max_lines: int = 0
) -> list[tuple[int, int]]:
    """Index ranges of independent stretches of dialogue: a new one starts after a silence of more than
    `gap_s` (measured start to start, as ContextManager does) or at a scene cut. A stretch longer than
    `max_lines` is cut at its longest pause, so several can be translated at once."""
    bounds: list[tuple[int, int]] = []
    pending = sorted(cuts)
    start = 0
    for i in range(1, len(cues)):
        cut = False
        while pending and cues[i].start >= pending[0]:
            pending.pop(0)
            cut = True
        if cut or cues[i].start - cues[i - 1].start > gap_s:
            bounds.append((start, i))
            start = i
    if cues:
        bounds.append((start, len(cues)))
    out: list[tuple[int, int]] = []
    while bounds:
        a, b = bounds.pop(0)
        if max_lines and b - a > max_lines:
            cut_at = max(range(a + 1, b), key=lambda j: cues[j].start - cues[j - 1].end)
            bounds[:0] = [(a, cut_at), (cut_at, b)]
        else:
            out.append((a, b))
    return out


def section_size(lines: int, slots: int) -> int:
    """Longest stretch to translate as one piece: 0 (no limit) with one slot; otherwise small enough that
    every slot gets work, but long enough that most lines still see their scene's earlier lines."""
    return 0 if slots <= 1 else max(40, -(-lines // (slots * 3)))


def _key(c: Cue) -> tuple[float, str]:
    return (round(c.start, 2), c.text)


class SectionFeed:
    """Stretches of merged cues handed to the translators in film order; `close()` ends the stream."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[list[Cue] | None] = asyncio.Queue()
        self.lines = 0

    def put(self, section: list[Cue]) -> None:
        if section:
            self.lines += len(section)
            self._queue.put_nowait(section)

    def close(self) -> None:
        self._queue.put_nowait(None)

    async def get(self) -> list[Cue] | None:
        item = await self._queue.get()
        if item is None:
            self._queue.put_nowait(None)  # every other worker sees the end too
        return item


class Sectioner:
    """Cuts recognized cues, as they arrive, into merged stretches for a SectionFeed: a stretch is handed
    over once a long silence follows it, or at its longest pause when it grows past `max_lines`."""

    def __init__(self, feed: SectionFeed, lang: Lang, *, max_lines: int = 60) -> None:
        self.feed, self.lang, self.max_lines = feed, lang, max_lines
        self._pending: list[Cue] = []

    def add(self, cues: Sequence[Cue]) -> None:
        for c in cues:
            if self._pending and c.start - self._pending[-1].start > SCENE_GAP_S:
                self._emit(len(self._pending))
            self._pending.append(c)
            if len(self._pending) > self.max_lines:
                p = self._pending
                self._emit(max(range(1, len(p)), key=lambda j: p[j].start - p[j - 1].end))

    def close(self) -> None:
        self._emit(len(self._pending))
        self.feed.close()

    def _emit(self, n: int) -> None:
        part, self._pending = self._pending[:n], self._pending[n:]
        self.feed.put(merge_cues(part, self.lang, recognized=True))


async def translate_cues(
    cues: Sequence[Cue],
    src: Lang,
    target: Lang,
    translator: Translator,
    *,
    context_lines: tuple[int, int] = (8, 16),
    lookahead: int = 3,
    glossary: Mapping[str, str] | None = None,
    extractor: BatchTermExtractor | None = None,
    done: Sequence[Cue] = (),
    scene_starts: Sequence[float] = (),
    on_progress: Callable[[list[Cue]], None] | None = None,
    save_every: int = 10,
    on_line: Callable[[int, int], None] | None = None,
    slots: int = 1,
) -> list[Cue]:
    """`cues` must already be merged. `done` = cues translated by an earlier, interrupted run."""
    terms = dict(glossary or {})
    if extractor and not done:
        texts = [c.text for c in cues]
        for i in range(0, len(texts), 40):
            terms = await _extract(extractor, texts[i : i + 40], src, target, terms)
    feed = SectionFeed()
    for a, b in split_sections(cues, cuts=scene_starts, max_lines=section_size(len(cues), slots)):
        feed.put(list(cues[a:b]))
    feed.close()
    return await translate_sections(
        feed,
        src,
        target,
        translator,
        context_lines=context_lines,
        lookahead=lookahead,
        glossary=terms,
        done=done,
        on_progress=on_progress,
        save_every=save_every,
        on_line=on_line,
        slots=slots,
    )


async def _extract(
    extractor: BatchTermExtractor, texts: Sequence[str], src: Lang, target: Lang, terms: dict[str, str]
) -> dict[str, str]:
    """Names and terms found in `texts`, added to `terms`; the first rendering of a term wins."""
    try:
        found = await extractor.extract_terms_batch(texts, src, target)
    except Exception:  # glossary is best-effort
        log.info("glossary pass failed for %d lines", len(texts), exc_info=True)
        return terms
    return {**{k: v for k, v in found.items() if k.strip() and v.strip()}, **terms}


async def translate_sections(
    feed: SectionFeed,
    src: Lang,
    target: Lang,
    translator: Translator,
    *,
    context_lines: tuple[int, int] = (8, 16),
    lookahead: int = 3,
    glossary: Mapping[str, str] | None = None,
    extractor: BatchTermExtractor | None = None,
    done: Sequence[Cue] = (),
    on_progress: Callable[[list[Cue]], None] | None = None,
    save_every: int = 10,
    on_line: Callable[[int, int], None] | None = None,
    slots: int = 1,
) -> list[Cue]:
    """Translate stretches as they arrive, `slots` at a time. Each stretch has its own context (earlier
    lines, forms of address), as after a long silence; the glossary is shared. `extractor` here looks for
    terms in each stretch just before it is translated (when the whole film is not known up front)."""
    terms = dict(glossary or {})
    finished = {_key(d): d.translation for d in done if d.translation}
    results: dict[tuple[float, str], Cue] = {}
    pin = getattr(translator, "for_slot", None)

    def report() -> None:
        if on_line:
            on_line(len(results), max(feed.lines, len(results)))
        if on_progress and len(results) % save_every == 0:
            on_progress(sorted(results.values(), key=lambda c: c.start))

    async def worker(slot: int) -> None:
        nonlocal terms
        mt: Translator = pin(slot) if pin and slots > 1 else translator
        while (section := await feed.get()) is not None:
            if extractor and not all(_key(c) in finished for c in section):
                terms = await _extract(extractor, [c.text for c in section], src, target, terms)
            ctx = ContextManager(
                target, min_lines=context_lines[0], max_lines=context_lines[1], glossary=terms
            )
            for i, c in enumerate(section):
                upcoming = [n.text for n in section[i + 1 : i + 1 + lookahead]]
                results[_key(c)] = await _translate_line(
                    mt, ctx, c, src, target, upcoming=upcoming, finished=finished
                )
                report()

    await asyncio.gather(*(worker(k) for k in range(max(1, slots))))
    ordered = sorted(results.values(), key=lambda c: c.start)
    if on_progress:
        on_progress(ordered)
    return ordered


async def _translate_line(
    translator: Translator,
    ctx: ContextManager,
    c: Cue,
    src: Lang,
    target: Lang,
    *,
    upcoming: Sequence[str],
    finished: Mapping[tuple[float, str], str | None],
) -> Cue:
    seg = Segment(0, c.text, src_lang=src, tgt_lang=target, speaker=c.speaker)
    if known := finished.get(_key(c)):
        ctx.begin(seg)
        seg.translation = known
        ctx.commit(seg)
        return replace(c, translation=known)
    pack = ctx.begin(seg, upcoming)
    seg.translation = "".join([p async for p in translator.translate(seg, target, pack)]).strip()
    if upcoming and _drifted(c.text, seg.translation):
        # a very short line sometimes gets the NEXT line translated instead: retry without the future
        retry = replace(pack, upcoming=())
        seg.translation = "".join([p async for p in translator.translate(seg, target, retry)]).strip()
    if _copied(c.text, seg.translation, pack.lines):
        # an earlier line's translation copied out of the context: retry this line on its own
        alone = replace(pack, lines=(), upcoming=())
        seg.translation = "".join([p async for p in translator.translate(seg, target, alone)]).strip()
    ctx.commit(seg)
    return Cue(c.start, c.end, c.text, seg.translation, c.speaker)
