"""Translator port implemented with the OpenAI SDK against llama-server's /v1 API (streaming)."""

from __future__ import annotations

import copy
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from livetrans.adapters.llm.prompts import BUILDERS, ThinkStripper
from livetrans.domain.context import ContextPack
from livetrans.domain.types import Lang, Segment, Style


# Sampling recommended on the Hy-MT3 model card (1.8B / 7B); Qwen3 non-thinking defaults otherwise.
@dataclass(frozen=True)
class Sampling:
    temperature: float
    top_p: float
    extra: dict[str, Any]  # llama.cpp-specific, sent through extra_body


_HYMT = Sampling(0.7, 0.6, {"top_k": 20, "repeat_penalty": 1.05})
SAMPLING: dict[str, Sampling] = {
    "hymt": _HYMT,
    "hymt-lite": _HYMT,
    "chat": Sampling(0.7, 0.8, {"top_k": 20, "chat_template_kwargs": {"enable_thinking": False}}),
}


def local_client(base_url: str) -> AsyncOpenAI:
    return AsyncOpenAI(base_url=f"{base_url.rstrip('/')}/v1", api_key="local", max_retries=1, timeout=120)


class LlamaTranslator:
    def __init__(
        self,
        base_url: str,
        prompt: str = "hymt",
        *,
        max_tokens: int = 200,
        preferences: Sequence[str] | None = None,
        style: Style = Style.NATURAL,
        slot: int | None = None,
    ) -> None:
        self.base_url = base_url
        self.slot = slot
        self._client = local_client(base_url)
        self.prompt = prompt
        self._build = BUILDERS[prompt]
        self._sampling = SAMPLING[prompt]
        self.max_tokens = max_tokens
        self.preferences = preferences
        self.style = style

    def for_slot(self, slot: int) -> LlamaTranslator:
        """The same translator pinned to one server slot, so a scene's prompts reuse that slot's cache."""
        other = copy.copy(self)
        other.slot = slot
        return other

    async def translate(self, seg: Segment, target: Lang, ctx: ContextPack) -> AsyncIterator[str]:
        messages = cast(
            "list[ChatCompletionMessageParam]",
            self._build(seg.text, target, ctx, self.preferences, style=self.style),
        )
        stream = await self._client.chat.completions.create(
            model="local",
            messages=messages,
            stream=True,
            max_tokens=self.max_tokens,
            temperature=self._sampling.temperature,
            top_p=self._sampling.top_p,
            extra_body={
                "cache_prompt": True,
                **({"id_slot": self.slot} if self.slot is not None else {}),
                **self._sampling.extra,
            },
        )
        stripper = ThinkStripper()
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content
            if delta and (out := stripper.feed(delta)):
                yield out
