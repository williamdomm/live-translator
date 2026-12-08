"""Glossary extraction and scene summaries with a general instruction LLM (e.g. Qwen3) behind
llama-server. Hy-MT3 is a translation specialist and is not asked to do these tasks.

Live mode runs these in the background (domain.context.MemoryWorker), so they never delay a line.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from livetrans.adapters.llm.prompts import LANG_NAMES, ThinkStripper
from livetrans.adapters.llm.translator import local_client
from livetrans.domain.types import Lang, Segment

_JSON_OBJECT = re.compile(r"\{.*?\}", re.S)


def _first_json_object(raw: str) -> dict[str, str]:
    m = _JSON_OBJECT.search(raw)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        k.strip(): v.strip()
        for k, v in data.items()
        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
    }


def parse_terms(raw: str, source: str, translation: str) -> dict[str, str]:
    """Keep only pairs that really occur in the source and the translation: an invented name never
    enters the glossary."""
    src_l, tr_l = source.lower(), translation.lower()
    return {k: v for k, v in _first_json_object(raw).items() if k.lower() in src_l and v.lower() in tr_l}


class LlamaMemory:
    """Implements domain.context.TermExtractor / Summarizer and batch.translate.BatchTermExtractor."""

    def __init__(self, base_url: str, *, max_tokens: int = 200) -> None:
        self._client = local_client(base_url)
        self.max_tokens = max_tokens

    async def _ask(self, prompt: str) -> str:
        resp = await self._client.chat.completions.create(
            model="local",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=self.max_tokens,
            temperature=0.2,
            extra_body={"cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}},
        )
        return ThinkStripper().feed(resp.choices[0].message.content or "")

    async def extract_terms(self, seg: Segment) -> dict[str, str]:
        if not seg.translation or not seg.src_lang or not seg.tgt_lang:
            return {}
        raw = await self._ask(
            f"{LANG_NAMES[seg.src_lang]} subtitle: {seg.text}\n"
            f"{LANG_NAMES[seg.tgt_lang]} translation: {seg.translation}\n\n"
            "List every person name, place name, organisation, and title or rank used as a name in the "
            "subtitle, each with exactly how the translation writes it. Answer with one JSON object mapping "
            'the subtitle term to the translated term, e.g. {"Mark": "Mark"}, or {} if there are none.'
        )
        return parse_terms(raw, seg.text, seg.translation)

    async def extract_terms_batch(self, lines: Sequence[str], src: Lang, target: Lang) -> dict[str, str]:
        """Batch mode, before translating: propose one rendering per name for the whole film."""
        hint = (
            " (Sino-Vietnamese readings for Chinese names, e.g. 雁门关 -> Nhạn Môn Quan)"
            if target is Lang.VI and src is Lang.ZH
            else ""
        )
        listing = "\n".join(f"- {line}" for line in lines)
        raw = await self._ask(
            f"{LANG_NAMES[src]} film subtitles:\n{listing}\n\n"
            "List the person names, place names, organisations and titles used as names in these lines, "
            f"each with the standard way to write it in {LANG_NAMES[target]} subtitles{hint}. "
            'Answer with one JSON object, e.g. {"Mark": "Mark"}, or {} if there are none.'
        )
        joined = "\n".join(lines).lower()
        return {k: v for k, v in _first_json_object(raw).items() if k.lower() in joined}

    async def summarize(self, lines: Sequence[Segment], previous: str, target: Lang) -> str:
        if not lines:
            return previous
        dialogue = "\n".join(
            f"- {'[' + s.speaker + '] ' if s.speaker else ''}{s.text} → {s.translation}" for s in lines
        )
        prior = f"Summary so far: {previous}\n\n" if previous else ""
        return (
            await self._ask(
                f"{prior}Latest lines of a film scene "
                f"(original → {LANG_NAMES[target]} subtitle):\n{dialogue}\n\n"
                "In at most two short English sentences, say who is talking to whom, their relationship "
                "(family, couple, friends, boss, ruler/subject...) and what is happening. Use names if known."
            )
        ).strip()
