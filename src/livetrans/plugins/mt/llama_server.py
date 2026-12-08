"""Translation through llama.cpp's `llama-server` (OpenAI-compatible HTTP API).

Using the server binary instead of Python bindings means new model architectures
work as soon as llama.cpp supports them, the same binary runs with Metal (Mac),
CUDA/Vulkan (940MX) or CPU, and the prompt prefix stays in its KV cache between lines.
"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import time
import urllib.request
from collections.abc import AsyncIterator, Iterator, Sequence
from pathlib import Path

from ...core.aio import iterate_in_thread
from ...core.context import ContextPack
from ...core.types import Lang, Segment
from .prompts import BUILDERS, ThinkStripper

# Sampling recommended on the Hy-MT3 model card (1.8B/7B); Qwen3 non-thinking defaults otherwise.
SAMPLING = {
    "hymt": {"temperature": 0.7, "top_p": 0.6, "top_k": 20, "repeat_penalty": 1.05},
    "hymt-lite": {"temperature": 0.7, "top_p": 0.6, "top_k": 20, "repeat_penalty": 1.05},
    "chat": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
             "chat_template_kwargs": {"enable_thinking": False}},
}


def _post(base_url: str, body: dict) -> urllib.request.Request:
    return urllib.request.Request(f"{base_url}/v1/chat/completions", data=json.dumps(body).encode(),
                                  headers={"Content-Type": "application/json"})


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LlamaServer:
    """Starts `llama-server` for one GGUF model; use as a context manager."""

    def __init__(self, model_path: str, *, n_gpu_layers: int = 99, ctx: int = 4096,
                 binary: str = "llama-server", log_path: Path | None = None) -> None:
        exe = shutil.which(binary)
        if exe is None:
            raise SystemExit(f"`{binary}` not found. Install llama.cpp (macOS: brew install llama.cpp; "
                             "Windows: release zip with CUDA or Vulkan from github.com/ggml-org/llama.cpp).")
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._cmd = [exe, "-m", model_path, "--host", "127.0.0.1", "--port", str(self.port),
                     "-ngl", str(n_gpu_layers), "-c", str(ctx), "--jinja"]
        self._log_path = log_path
        self._proc: subprocess.Popen | None = None
        self.load_s: float | None = None

    def __enter__(self) -> "LlamaServer":
        log = open(self._log_path, "w") if self._log_path else subprocess.DEVNULL
        t0 = time.perf_counter()
        self._proc = subprocess.Popen(self._cmd, stdout=log, stderr=subprocess.STDOUT)
        deadline = t0 + 600
        while time.perf_counter() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"llama-server exited with {self._proc.returncode}; see {self._log_path}")
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=1) as r:
                    if r.status == 200:
                        self.load_s = time.perf_counter() - t0
                        return self
            except OSError:
                pass
            time.sleep(0.2)
        raise TimeoutError("llama-server did not become healthy in 600 s")

    def __exit__(self, *exc: object) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None


class LlamaServerTranslator:
    """Implements core.interfaces.Translator against a running llama-server."""

    def __init__(self, base_url: str, prompt: str = "hymt", *, max_tokens: int = 200,
                 preferences: Sequence[str] | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.prompt = prompt
        self.build = BUILDERS[prompt]
        self.max_tokens = max_tokens
        self.preferences = preferences

    def _stream(self, messages: list[dict[str, str]]) -> Iterator[str]:
        body = {"messages": messages, "stream": True, "max_tokens": self.max_tokens,
                "cache_prompt": True, **SAMPLING[self.prompt]}
        with urllib.request.urlopen(_post(self.base_url, body), timeout=120) as resp:
            for raw in resp:
                line = raw.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
                if delta:
                    yield delta

    async def translate(self, seg: Segment, target: Lang, ctx: ContextPack) -> AsyncIterator[str]:
        messages = self.build(seg.text, target, ctx, self.preferences)
        stripper = ThinkStripper()
        async for piece in iterate_in_thread(lambda: self._stream(messages)):
            out = stripper.feed(piece)
            if out:
                yield out
