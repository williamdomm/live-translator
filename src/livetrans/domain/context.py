"""Keeps translations of consecutive lines connected.

Layers, from cheapest to most expensive:

1. SentenceMerger  - joins a sentence split over two subtitle lines / STT segments
                     ("I told you that..." + "...I was at work.") before it is translated.
2. ContextManager  - short-term: the scene's previous lines with their translations, kept as a
                     block window (grows to max_lines, then drops to min_lines) so the prompt prefix
                     stays identical between lines and llama-server can reuse its KV cache.
                   - scene cuts: a long silence (or an explicit new_scene()) clears the short-term
                     context so one scene's pronouns do not leak into the next.
                   - long-term memory for the whole film: glossary of names/terms (user-given wins,
                     then first-seen auto terms) and the Vietnamese forms of address already used.
                   - optional scene summary written by a general LLM in the background.
3. MemoryWorker    - runs term extraction / summarisation in the background so it never delays
                     the line being translated.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

from livetrans.domain.types import Lang, Segment, now

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------------------
# What the translator receives
# ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ContextPack:
    lines: tuple[Segment, ...] = ()  # earlier lines of this scene, oldest first, translated
    glossary: Mapping[str, str] = field(default_factory=dict)
    summary: str = ""  # "who talks to whom, what is happening"
    address: str = ""  # forms of address already used in this scene
    upcoming: tuple[str, ...] = ()  # next source lines (batch mode only: the future is known)

    @property
    def empty(self) -> bool:
        return not (self.lines or self.glossary or self.summary or self.address or self.upcoming)


EMPTY = ContextPack()


# ---------------------------------------------------------------------------------------
# 1. Sentence merging
# ---------------------------------------------------------------------------------------
_ELLIPSIS = ("...", "…")
_OPEN_END = ",，、-—:;：；"
_EN_CONNECTORS = {
    "and",
    "but",
    "or",
    "that",
    "to",
    "the",
    "a",
    "an",
    "of",
    "if",
    "because",
    "when",
    "so",
    "with",
    "for",
    "in",
    "on",
    "at",
    "my",
    "your",
    "his",
    "her",
    "their",
    "our",
    "is",
    "are",
    "was",
    "were",
    "who",
    "which",
    "than",
    "as",
    "about",
    "from",
    "into",
    "until",
    "unless",
    "while",
}
_CJK = {Lang.JA, Lang.ZH}
_SENTENCE_END = tuple("。！？!?.")
# Line endings that leave a sentence hanging. Endings that also close sentences in everyday speech are left
# out on purpose: Chinese 的 ("我会去的"), 在 ("我在"), 对 ("right"); Vietnamese "mà" ("Đi mà!").
_JA_HANGING = (
    "けれども", "けれど", "けど", "ながら", "のに", "ので", "から", "ても", "でも", "たら", "れば", "なら",
    "て", "で", "が", "し",
)  # fmt: skip
_ZH_HANGING = (
    "因为", "所以", "但是", "可是", "如果", "要是", "虽然", "而且", "并且", "然后", "还有", "不过", "或者",
    "以及", "等到", "的话", "把", "被", "给", "跟", "和", "就",
)  # fmt: skip
_VI_HANGING = {
    "thì", "là", "và", "nhưng", "vì", "nên", "của", "để", "với", "cho", "rằng", "nếu", "khi", "hoặc", "bởi",
}  # fmt: skip
# Short replies that stand on their own: never glued to the line before them.
_BACKCHANNELS = {
    Lang.JA: {"うん", "はい", "ええ", "そう", "そうか", "へえ", "ああ", "ほう", "なるほど", "いいえ", "いや"},
    Lang.ZH: {"嗯", "对", "好", "是", "哦", "啊", "好的", "对啊", "是啊", "不", "没有", "行"},
    Lang.EN: {"yeah", "yes", "no", "okay", "ok", "uh-huh", "right", "sure", "mm-hmm", "hmm", "nope", "yep"},
    Lang.VI: {"ừ", "vâng", "dạ", "ờ", "ừm", "được", "ok", "không", "đúng", "rồi"},
}


def is_backchannel(text: str, lang: Lang | None) -> bool:
    core = re.sub(r"[^\w'-]", "", text.lower())
    return lang is not None and bool(core) and core in _BACKCHANNELS.get(lang, set())


def continuation(text: str, lang: Lang | None) -> int:
    """How clearly a line stops mid-sentence: 0 not at all, 1 weakly (it only ends with a comma, dash or
    colon), 2 clearly (an ellipsis, or a word that cannot end a sentence). Many subtitles carry no final
    punctuation at all, so a missing period alone is NOT a signal (holding those would delay every line)."""
    t = text.rstrip()
    if not t or (t.endswith(_SENTENCE_END) and not t.endswith(_ELLIPSIS)):
        return 0
    if t.endswith(_ELLIPSIS):
        return 2
    if t[-1] in _OPEN_END:
        return 1
    if lang in _CJK:
        return 2 if t.endswith(_JA_HANGING if lang is Lang.JA else _ZH_HANGING) else 0
    last = re.sub(r"[^\w']", "", t.split()[-1]).lower()
    hanging = {Lang.EN: _EN_CONNECTORS, Lang.VI: _VI_HANGING}.get(lang, set())  # type: ignore[arg-type]
    return 2 if last in hanging else 0


def needs_continuation(text: str, lang: Lang | None) -> bool:
    return continuation(text, lang) > 0


def _join(a: str, b: str, lang: Lang | None) -> str:
    a, b = a.rstrip(), b.lstrip()
    for e in _ELLIPSIS:
        if a.endswith(e):
            a = a[: -len(e)].rstrip()
        if b.startswith(e):
            b = b[len(e) :].lstrip()
    if a.endswith(("-", "—")):
        a = a[:-1].rstrip()
    return a + b if lang in _CJK else f"{a} {b}"


class SentenceMerger:
    """Holds a fragment that ends mid-sentence until the next one arrives (or max_wait_s passes)."""

    def __init__(
        self,
        max_wait_s: float = 1.2,
        max_parts: int = 3,
        weak_wait_s: float | None = None,
        bare_wait_s: float | None = None,
    ) -> None:
        """`weak_wait_s`: shorter wait for a line that only ends with a comma. Recognizers put commas where
        the speaker paused, also between two people's lines, so for recognized speech only a short pause
        counts as the same sentence. `bare_wait_s`: wait for a line with no punctuation at its end at all;
        recognizers close every finished sentence, so for recognized speech such a line was cut off."""
        self.max_wait_s = max_wait_s
        self.weak_wait_s = max_wait_s if weak_wait_s is None else weak_wait_s
        self.bare_wait_s = bare_wait_s
        self.max_parts = max_parts
        self._wait = max_wait_s
        self._buf: list[Segment] = []
        self._held_at = 0.0

    @property
    def pending(self) -> bool:
        return bool(self._buf)

    @property
    def deadline(self) -> float:
        return self._held_at + self._wait

    def push(self, seg: Segment, t: float | None = None, t_end: float | None = None) -> list[Segment]:
        """`t` = when the segment arrived (or started); `t_end` = when it ended, if known. A held
        fragment waits max_wait_s from its end, so gaps between subtitle cues are measured right."""
        t = now() if t is None else t
        out: list[Segment] = []
        reply = is_backchannel(seg.text, seg.src_lang)
        if self._buf and (seg.speaker != self._buf[-1].speaker or t > self.deadline or reply):
            out.append(self._merge())
        if reply:  # "うん", "No!": someone answering, not the rest of the held sentence
            return [*out, seg]
        self._buf.append(seg)
        last = self._buf[-1]
        strength = continuation(last.text, last.src_lang)
        bare = self.bare_wait_s is not None and last.text.rstrip()[-1:].isalnum()
        if (strength or bare) and len(self._buf) < self.max_parts:
            self._held_at = t if t_end is None else t_end
            if strength:
                self._wait = self.max_wait_s if strength == 2 else self.weak_wait_s
            else:
                self._wait = self.bare_wait_s or 0.0
        else:
            out.append(self._merge())
        return out

    def flush_due(self, t: float | None = None) -> list[Segment]:
        t = now() if t is None else t
        return [self._merge()] if self._buf and t >= self.deadline else []

    def flush(self) -> list[Segment]:
        return [self._merge()] if self._buf else []

    def _merge(self) -> Segment:
        parts, self._buf = self._buf, []
        if len(parts) == 1:
            return parts[0]
        first = parts[0]
        text = first.text
        for p in parts[1:]:
            text = _join(text, p.text, first.src_lang)
        durations = [p.duration_s for p in parts if p.duration_s is not None]
        return replace(
            first,
            text=text,
            parts=tuple(p.id for p in parts),
            duration_s=sum(durations) if durations else None,
            marks=dict(first.marks),
        )


# ---------------------------------------------------------------------------------------
# 2. Context + memory
# ---------------------------------------------------------------------------------------
# Words that, in a Vietnamese subtitle, are almost always forms of address (ambiguous ones such
# as "con", "cô", "ta" are left out to avoid telling the model something false).
VI_ADDRESS = (
    "anh",
    "em",
    "chị",
    "cậu",
    "tớ",
    "mày",
    "tao",
    "ông",
    "bà",
    "cháu",
    "bố",
    "mẹ",
    "bệ hạ",
    "thần",
    "trẫm",
    "ngươi",
    "tôi",
    "chú",
    "bác",
)
_VI_ADDRESS_RE = re.compile(
    r"(?<!\w)(" + "|".join(sorted(VI_ADDRESS, key=len, reverse=True)) + r")(?!\w)", re.IGNORECASE
)

_EN_NAME_STOP = {
    "I",
    "I'm",
    "I'll",
    "I've",
    "I'd",
    "OK",
    "Okay",
    "God",
    "Mr",
    "Mrs",
    "Ms",
    "Dr",
    "Sir",
    "Mom",
    "Dad",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
}
_KATAKANA_RUN = re.compile(r"[ァ-ヴー]{3,}")
_HAN = re.compile(r"[一-鿿]")


def term_candidates(seg: Segment) -> list[str]:
    """Cheap guess at proper nouns worth adding to the glossary."""
    if seg.src_lang is Lang.EN:
        found = []
        for sentence in re.split(r"(?<=[.!?])\s+", seg.text):
            words = re.findall(r"[A-Za-z][\w'-]*", sentence)
            found += [w for w in words[1:] if w[0].isupper() and w not in _EN_NAME_STOP and len(w) > 1]
        return found
    if seg.src_lang is Lang.JA:
        return _KATAKANA_RUN.findall(seg.text)
    if seg.src_lang is Lang.ZH:
        # No cheap name detector for Chinese: any line with enough Han characters is a candidate.
        return [seg.text] if len(_HAN.findall(seg.text)) >= 4 else []
    return []


class ContextManager:
    def __init__(
        self,
        target: Lang,
        *,
        min_lines: int = 8,
        max_lines: int = 16,
        scene_gap_s: float = 10.0,
        glossary: Mapping[str, str] | None = None,
        track_address: bool = True,
        summary_every: int = 0,
        max_terms: int = 200,
    ) -> None:
        if max_lines and min_lines > max_lines:
            raise ValueError("min_lines must be <= max_lines")
        self.target = target
        self.min_lines, self.max_lines = min_lines, max_lines
        self.scene_gap_s = scene_gap_s
        self.user_glossary = dict(glossary or {})
        self.auto_terms: dict[str, str] = {}
        self._track_address = track_address
        self.summary_every = summary_every
        self.max_terms = max_terms
        self.scene = 0
        self.summary = ""
        self._lines: list[Segment] = []
        self._address: Counter[tuple[str | None, str]] = Counter()
        self._last_t: float | None = None
        self._since_summary = 0

    # -- per line ------------------------------------------------------------------------
    def begin(self, seg: Segment, upcoming: Sequence[str] = ()) -> ContextPack:
        """Call before translating `seg`; detects scene cuts by silence and returns the context."""
        t = seg.marks.get("source")
        if t is not None and self._last_t is not None and t - self._last_t > self.scene_gap_s:
            self.new_scene()
        if t is not None:
            self._last_t = t
        if not self.max_lines:
            return ContextPack(glossary=self.glossary)
        return ContextPack(
            tuple(self._lines), self.glossary, self.summary, self._address_note(), tuple(upcoming)
        )

    def peek(self) -> ContextPack:
        """The current context without registering a line (for drafts of unfinished sentences)."""
        if not self.max_lines:
            return ContextPack(glossary=self.glossary)
        return ContextPack(tuple(self._lines), self.glossary, self.summary, self._address_note())

    def commit(self, seg: Segment) -> None:
        """Call once `seg.translation` is final."""
        if not seg.translation or not self.max_lines:
            return
        if self._lines and self._lines[-1].text == seg.text:
            return  # the same subtitle read again (OCR) adds no context
        self._lines.append(seg)
        if len(self._lines) > self.max_lines:
            self._lines = self._lines[-self.min_lines :]  # block drop keeps the prefix stable
        if self._track_address and self.target is Lang.VI:
            for m in _VI_ADDRESS_RE.findall(seg.translation):
                self._address[(seg.speaker, m.lower())] += 1
        self._since_summary += 1

    def new_scene(self) -> None:
        self.scene += 1
        self._lines.clear()
        self._address.clear()
        self.summary = ""
        self._since_summary = 0

    # -- long-term memory ----------------------------------------------------------------
    @property
    def glossary(self) -> dict[str, str]:
        return {**self.auto_terms, **self.user_glossary}  # user entries win

    def add_terms(self, terms: Mapping[str, str]) -> None:
        for raw_src, raw_tgt in terms.items():
            src, tgt = raw_src.strip(), raw_tgt.strip()
            if not src or not tgt or src in self.user_glossary or src in self.auto_terms:
                continue  # first-seen rendering wins: consistency beats a later variant
            if len(self.auto_terms) >= self.max_terms:
                break
            self.auto_terms[src] = tgt

    def wants_terms(self, seg: Segment) -> bool:
        known = self.glossary
        return any(c not in known for c in term_candidates(seg))

    def wants_summary(self) -> bool:
        return bool(self.summary_every) and self._since_summary >= self.summary_every

    def set_summary(self, text: str) -> None:
        self.summary = text.strip()[:400]
        self._since_summary = 0

    @property
    def lines(self) -> tuple[Segment, ...]:
        return tuple(self._lines)

    def _address_note(self) -> str:
        if not self._address:
            return ""
        by_speaker: dict[str | None, list[str]] = {}
        for (speaker, word), _ in self._address.most_common():
            by_speaker.setdefault(speaker, [])
            if len(by_speaker[speaker]) < 6:
                by_speaker[speaker].append(word)
        if list(by_speaker) == [None]:
            return ", ".join(by_speaker[None])
        return "; ".join(f"{s or '?'}: {', '.join(ws)}" for s, ws in by_speaker.items())


# ---------------------------------------------------------------------------------------
# 3. Background memory work
# ---------------------------------------------------------------------------------------
class TermExtractor(Protocol):
    async def extract_terms(self, seg: Segment) -> dict[str, str]: ...


class Summarizer(Protocol):
    async def summarize(self, lines: Sequence[Segment], previous: str, target: Lang) -> str: ...


class MemoryWorker:
    """Runs at most one extraction and one summary at a time, off the translation path."""

    def __init__(self, extractor: TermExtractor | None = None, summarizer: Summarizer | None = None) -> None:
        self.extractor = extractor
        self.summarizer = summarizer
        self._tasks: dict[str, asyncio.Task] = {}

    def after_commit(self, seg: Segment, ctx: ContextManager) -> None:
        if self.extractor and ctx.wants_terms(seg) and not self._busy("terms"):
            self._tasks["terms"] = asyncio.create_task(self._terms(seg, ctx))
        if self.summarizer and ctx.wants_summary() and not self._busy("summary"):
            self._tasks["summary"] = asyncio.create_task(self._summary(ctx))

    async def drain(self) -> None:
        tasks = [t for t in self._tasks.values() if not t.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _busy(self, key: str) -> bool:
        t = self._tasks.get(key)
        return t is not None and not t.done()

    async def _terms(self, seg: Segment, ctx: ContextManager) -> None:
        assert self.extractor is not None
        try:
            ctx.add_terms(await self.extractor.extract_terms(seg))
        except Exception:  # memory is best-effort; never break translation
            log.info("term extraction failed for line %d", seg.id, exc_info=True)

    async def _summary(self, ctx: ContextManager) -> None:
        assert self.summarizer is not None
        scene = ctx.scene
        try:
            text = await self.summarizer.summarize(ctx.lines, ctx.summary, ctx.target)
        except Exception:
            return
        if ctx.scene == scene:  # drop a summary that finished after a scene cut
            ctx.set_summary(text)
