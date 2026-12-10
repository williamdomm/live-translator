"""Whole-video translation: the future is known, so every line also sees the next lines.

Order of work for one video:
  1. merge cues that split one sentence (the merged cue spans both time ranges);
  2. optional glossary pass over all lines with the memory LLM (names rendered once, reused);
  3. translate line by line with earlier lines + upcoming lines + glossary as context;
  4. save after every few lines so an interrupted run resumes where it stopped.
"""

from __future__ import annotations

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
) -> list[Cue]:
    """`cues` must already be merged. `done` = cues translated by an earlier, interrupted run."""
    ctx = ContextManager(
        target, min_lines=context_lines[0], max_lines=context_lines[1], scene_gap_s=10.0, glossary=glossary
    )
    if extractor and not done:
        texts = [c.text for c in cues]
        for i in range(0, len(texts), 40):
            try:
                ctx.add_terms(await extractor.extract_terms_batch(texts[i : i + 40], src, target))
            except Exception:  # glossary is best-effort
                log.info("glossary pass failed for lines %d-%d", i, i + 40, exc_info=True)

    result: list[Cue] = []
    cuts = sorted(scene_starts)
    for i, c in enumerate(cues):
        while cuts and c.start >= cuts[0]:  # the film cut to another scene before this line
            cuts.pop(0)
            if i:
                ctx.new_scene()
        seg = Segment(i, c.text, src_lang=src, tgt_lang=target, speaker=c.speaker)
        seg.marks["source"] = c.start  # media time: scene cuts are detected from gaps in the film
        if i < len(done) and done[i].text == c.text and done[i].translation:
            ctx.begin(seg)
            seg.translation = done[i].translation
            ctx.commit(seg)
            result.append(done[i])
            continue
        upcoming = [n.text for n in cues[i + 1 : i + 1 + lookahead]]
        pack = ctx.begin(seg, upcoming)
        parts = [p async for p in translator.translate(seg, target, pack)]
        seg.translation = "".join(parts).strip()
        if upcoming and _drifted(c.text, seg.translation):
            # a very short line sometimes gets the NEXT line translated instead: retry without the future
            parts = [p async for p in translator.translate(seg, target, replace(pack, upcoming=()))]
            seg.translation = "".join(parts).strip()
        if _copied(c.text, seg.translation, pack.lines):
            # an earlier line's translation copied out of the context: retry this line on its own
            alone = replace(pack, lines=(), upcoming=())
            seg.translation = "".join([p async for p in translator.translate(seg, target, alone)]).strip()
        ctx.commit(seg)
        result.append(Cue(c.start, c.end, c.text, seg.translation, c.speaker))
        if on_line:
            on_line(len(result), len(cues))
        if on_progress and (len(result) % save_every == 0 or i == len(cues) - 1):
            on_progress(result)
    return result
