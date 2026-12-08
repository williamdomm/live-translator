"""Glossary extraction and scene summaries with a general instruction LLM (e.g. Qwen3) behind
llama-server. Hy-MT3 is a translation specialist and is not asked to do these tasks.

Both run in the background (core.context.MemoryWorker), so their latency never delays a line.
"""

from __future__ import annotations

import asyncio
import json
import re
import urllib.request
from collections.abc import Sequence

from ...core.types import Lang, Segment
from .prompts import LANG_NAMES, ThinkStripper


def parse_terms(raw: str, source: str, translation: str) -> dict[str, str]:
    """Pull the first JSON object out of `raw`, keeping only pairs that really occur in the
    source and the translation: an invented name never enters the glossary."""
    m = re.search(r"\{.*?\}", raw, re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    src_l, tr_l = source.lower(), translation.lower()
    return {k.strip(): v.strip() for k, v in data.items()
            if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
            and k.strip().lower() in src_l and v.strip().lower() in tr_l}


class LlamaServerMemory:
    """Implements core.context.TermExtractor and Summarizer."""

    def __init__(self, base_url: str, *, max_tokens: int = 160) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_tokens = max_tokens

    def _complete(self, messages: list[dict[str, str]]) -> str:
        body = {"messages": messages, "max_tokens": self.max_tokens, "temperature": 0.2,
                "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}}
        req = urllib.request.Request(f"{self.base_url}/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            content = json.load(resp)["choices"][0]["message"]["content"] or ""
        return ThinkStripper().feed(content)

    async def _ask(self, messages: list[dict[str, str]]) -> str:
        return await asyncio.to_thread(self._complete, messages)

    async def extract_terms(self, seg: Segment) -> dict[str, str]:
        if not seg.translation:
            return {}
        src = LANG_NAMES.get(seg.src_lang, "source") if seg.src_lang else "source"
        tgt = LANG_NAMES.get(seg.tgt_lang, "target") if seg.tgt_lang else "target"
        prompt = (
            f"{src} subtitle: {seg.text}\n{tgt} translation: {seg.translation}\n\n"
            "List every person name, place name, organisation, and title or rank used as a name in the "
            "subtitle, each with exactly how the translation writes it. Answer with one JSON object "
            'mapping the subtitle term to the translated term, e.g. {"Mark": "Mark"}, or {} if there are none.'
        )
        raw = await self._ask([{"role": "user", "content": prompt}])
        return parse_terms(raw, seg.text, seg.translation)

    async def summarize(self, lines: Sequence[Segment], previous: str, target: Lang) -> str:
        if not lines:
            return previous
        dialogue = "\n".join(
            f"- {'[' + s.speaker + '] ' if s.speaker else ''}{s.text} → {s.translation}" for s in lines
        )
        prompt = (
            (f"Summary so far: {previous}\n\n" if previous else "")
            + f"Latest lines of a film scene (original → {LANG_NAMES[target]} subtitle):\n{dialogue}\n\n"
            "In at most two short English sentences, say who is talking to whom, their relationship "
            "(family, couple, friends, boss, ruler/subject...) and what is happening. Use names if known."
        )
        return (await self._ask([{"role": "user", "content": prompt}])).strip()

    async def extract_terms_batch(self, lines: Sequence[str], src: Lang, target: Lang) -> dict[str, str]:
        """Batch mode, before translating: propose one rendering per name for the whole film."""
        text = "\n".join(f"- {l}" for l in lines)
        prompt = (
            f"{LANG_NAMES[src]} film subtitles:\n{text}\n\n"
            "List the person names, place names, organisations and titles used as names in these lines, "
            f"each with the standard way to write it in {LANG_NAMES[target]} subtitles"
            + (" (Sino-Vietnamese readings for Chinese names, e.g. 雁门关 -> Nhạn Môn Quan)"
               if target is Lang.VI and src is Lang.ZH else "")
            + '. Answer with one JSON object, e.g. {"Mark": "Mark"}, or {} if there are none.'
        )
        raw = await self._ask([{"role": "user", "content": prompt}])
        joined = "\n".join(lines).lower()
        m = re.search(r"\{.*?\}", raw, re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except json.JSONDecodeError:
            return {}
        return {k.strip(): v.strip() for k, v in data.items() if isinstance(k, str) and isinstance(v, str)
                and k.strip() and v.strip() and k.strip().lower() in joined}
