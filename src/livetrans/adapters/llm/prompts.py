"""Prompt builders for film-dialogue translation.

`hymt` follows the Hy-MT3 model card templates (no system prompt; Background
Information + Translation Tasks + Terminology). `chat` is a system-prompt style
used for general instruction models such as Qwen3.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from livetrans.adapters.llm.styles import examples_block, style_terms
from livetrans.domain.context import EMPTY, ContextPack
from livetrans.domain.types import Lang, Style

LANG_NAMES = {Lang.VI: "Vietnamese", Lang.EN: "English", Lang.JA: "Japanese", Lang.ZH: "Chinese"}


def default_preferences(target: Lang) -> list[str]:
    prefs = [
        "This is one line of film dialogue: translate it as natural, spoken "
        f"{LANG_NAMES[target]} that a native speaker would actually say, short enough for a subtitle.",
    ]
    if target is Lang.VI:
        prefs.append(
            "Choose Vietnamese forms of address (anh/em, cậu/tớ, ông/cháu, bệ hạ/thần, ...) from the "
            "speakers' relationship, and keep them consistent with the earlier translated lines."
        )
    return prefs


def _lines_block(ctx: ContextPack) -> str:
    rows = []
    for c in ctx.lines:
        if c.translation:
            who = f"[{c.speaker}] " if c.speaker else ""
            rows.append(f"- {who}{c.text} → {c.translation}")
    return "Earlier lines in this scene (source → translation):\n" + "\n".join(rows) if rows else ""


def _background(
    ctx: ContextPack, full: bool = True, style: Style = Style.NATURAL, target: Lang = Lang.VI
) -> str:
    """Ordered from most to least stable so the prompt prefix changes as late as possible."""
    parts = [b] if (b := examples_block(style, target)) else []
    if full and ctx.summary:
        parts.append(f"Scene so far: {ctx.summary}")
    lines = _lines_block(ctx)
    if lines:
        parts.append(lines)
    if full and ctx.address:
        parts.append(f"Vietnamese forms of address already used in this scene: {ctx.address}.")
    if full and ctx.upcoming:  # Hy-MT3-1.8B sometimes translated these next lines too
        parts.append(
            "Next lines, for context only (do not translate them):\n"
            + "\n".join(f"- {u}" for u in ctx.upcoming)
        )
    return "\n\n".join(parts)


def _glossary_block(glossary: Mapping[str, str] | None, style_pairs: Mapping[str, str] | None = None) -> str:
    """The film's glossary wins over a style's word list when both name a term."""
    glossary = {**(style_pairs or {}), **(glossary or {})}
    if not glossary:
        return ""
    pairs = "\n".join(f"{k} translates to {v}" for k, v in glossary.items())
    return f"Reference the following translations:\n{pairs}\n\n"


def hymt_messages(
    text: str,
    target: Lang,
    ctx: ContextPack = EMPTY,
    preferences: Sequence[str] | None = None,
    *,
    style: Style = Style.NATURAL,
    full_background: bool = True,
) -> list[dict[str, str]]:
    lang = LANG_NAMES[target]
    prefs = list(default_preferences(target) if preferences is None else preferences)
    background = _background(ctx, full_background, style, target)
    glossary = _glossary_block(ctx.glossary, style_terms(style, text, target))
    if not background and not prefs:
        body = (
            f"Translate the following text into {lang}. Note that you should only output the "
            f"translated result without any additional explanation:\n\n{text}"
        )
        return [{"role": "user", "content": glossary + body}]

    # Order = most stable first, so llama-server reuses the cached prefix and only evaluates the
    # new context line + the source + one short instruction per subtitle line.
    parts = []
    if prefs:
        parts.append("[Translation Tasks]\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(prefs, 1)))
    if background:
        parts.append(f"[Background Information]\n{background}")
    parts.append(f"[Source Text]\n{text}")
    consider = ", taking the background information into consideration" if background else ""
    parts.append(
        f"Translate the [Source Text] into {lang}{consider}. "
        "Only output the translated result without any additional explanation."
    )
    return [{"role": "user", "content": glossary + "\n\n".join(parts)}]


def hymt_lite_messages(
    text: str,
    target: Lang,
    ctx: ContextPack = EMPTY,
    preferences: Sequence[str] | None = None,
    *,
    style: Style = Style.NATURAL,
) -> list[dict[str, str]]:
    """For Hy-MT3-1.8B, which follows multi-constraint prompts poorly (IFMTBench Complex 55.6
    vs 76.2 for 7B): earlier lines, style examples and the glossary only; no summary, address note,
    task list or next lines (it translated the next lines along with the current one)."""
    return hymt_messages(text, target, ctx, preferences=[], style=style, full_background=False)


def chat_messages(
    text: str,
    target: Lang,
    ctx: ContextPack = EMPTY,
    preferences: Sequence[str] | None = None,
    *,
    style: Style = Style.NATURAL,
) -> list[dict[str, str]]:
    prefs = list(default_preferences(target) if preferences is None else preferences)
    system = "\n".join(
        [f"You are a professional film subtitle translator into {LANG_NAMES[target]}."]
        + [f"- {p}" for p in prefs]
        + ["- Output only the translation, no notes or quotes."]
    )
    extra = "\n\n".join(
        b
        for b in (
            _glossary_block(ctx.glossary, style_terms(style, text, target)).strip(),
            _background(ctx, True, style, target),
        )
        if b
    )
    if extra:
        system += "\n\n" + extra
    return [{"role": "system", "content": system}, {"role": "user", "content": text}]


BUILDERS = {"hymt": hymt_messages, "hymt-lite": hymt_lite_messages, "chat": chat_messages}


class ThinkStripper:
    """Drops a leading <think>...</think> block from a token stream (Qwen3 may emit an empty one)."""

    def __init__(self) -> None:
        self._buf = ""
        self._state = "start"  # start -> (inside ->) pass

    def feed(self, piece: str) -> str:
        if self._state == "pass":
            return piece
        self._buf += piece
        if self._state == "start":
            stripped = self._buf.lstrip()
            if "<think>".startswith(stripped):  # still could become <think>
                return ""
            if not stripped.startswith("<think>"):
                self._state = "pass"
                out, self._buf = self._buf.lstrip(), ""
                return out
            self._state = "inside"
        end = self._buf.find("</think>")
        if end < 0:
            return ""
        self._state = "pass"
        out, self._buf = self._buf[end + len("</think>") :].lstrip(), ""
        return out
