"""Run llama.cpp's `llama-server` for one GGUF model.

The server binary (not Python bindings) is used so new model architectures work as soon as llama.cpp
supports them, the same binary runs on Metal (Mac), CUDA 12 / Vulkan (940MX) or CPU, and the prompt
prefix stays in its KV cache between lines.
"""

from __future__ import annotations

import atexit
import logging
import shutil
import socket
import subprocess
import time
from pathlib import Path
from types import TracebackType
from typing import IO, Self

import httpx
from tenacity import Retrying, retry_if_exception_type, stop_after_delay, wait_fixed

from livetrans.config.runtime import bundled_tool, no_window_flags
from livetrans.config.settings import Settings, get_settings
from livetrans.errors import ToolMissingError

log = logging.getLogger(__name__)

INSTALL_HINT = (
    "Install llama.cpp — macOS: `brew install llama.cpp`; Windows: release zip from "
    "github.com/ggml-org/llama.cpp (CUDA 12.x or Vulkan build for a 940MX) on PATH."
)


class _NotReadyError(Exception):
    pass


_running: set[subprocess.Popen[bytes]] = set()  # servers of this process, stopped with it


@atexit.register
def stop_all_servers() -> None:
    """Stop every server this process started. A run in a background thread is cut off when the app quits,
    before its `with` block can end; without this the server would stay behind, holding the model's memory."""
    for proc in list(_running):
        _stop(proc)


def _stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    _running.discard(proc)


def find_llama_server(binary: str | None = None) -> str | None:
    """An explicit binary or LIVETRANS_LLAMA_SERVER wins; then the copy shipped with a packaged build
    (a version known to work); then `llama-server` on PATH."""
    configured = binary or get_settings().llama_server
    default = Settings.model_fields["llama_server"].default
    if configured != default:
        return shutil.which(configured)
    bundled = bundled_tool("llama-server")
    return str(bundled) if bundled else shutil.which(configured)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LlamaServer:
    def __init__(
        self,
        model_path: str,
        *,
        n_gpu_layers: int | None = 99,
        ctx: int = 4096,
        binary: str | None = None,
        log_path: Path | None = None,
        startup_timeout_s: float = 600,
        draft_model_path: str | None = None,
        draft_max: int = 8,
        speculation: str | None = None,
        kv_cache_type: str | None = None,
        slots: int = 1,
        cpu_threads: int | None = None,
    ) -> None:
        """`slots`: requests served at once, each with its own `ctx` tokens of KV cache; a client pins a
        stream of related requests to one slot (`id_slot`) so its prompt prefix stays cached there.
        `draft_model_path`: a small model of the same family (shared tokenizer) proposes tokens the
        main model verifies in one pass -> same output, fewer slow steps (speculative decoding).
        `speculation`: a draft-free method instead, e.g. "ngram-cache" (reuses n-grams from the prompt)."""
        exe = find_llama_server(binary)
        if exe is None:
            raise ToolMissingError(f"`llama-server` not found. {INSTALL_HINT}")
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._cmd = [
            exe,
            "-m",
            model_path,
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            *(["-ngl", str(n_gpu_layers)] if n_gpu_layers is not None else []),
            "-c",
            str(ctx * slots),
            "--jinja",
            # explicit slots: with automatic ones, consecutive lines landed on different KV caches and
            # the shared prompt prefix was evaluated again every time
            "-np",
            str(slots),
            "--cache-reuse",
            "256",
        ]
        if cpu_threads:
            self._cmd += ["-t", str(cpu_threads), "-tb", str(cpu_threads), "--poll", "0"]
        if kv_cache_type:  # a quantized V cache requires flash attention
            self._cmd += ["-fa", "on", "-ctk", kv_cache_type, "-ctv", kv_cache_type]
        if draft_model_path:
            # recent llama.cpp builds default to --spec-type none: the draft model is loaded but unused
            self._cmd += [
                "-md",
                draft_model_path,
                "-ngld",
                str(99 if n_gpu_layers is None else n_gpu_layers),
                "--spec-type",
                "draft-simple",
                "--spec-draft-n-max",
                str(draft_max),
            ]
        elif speculation:
            self._cmd += ["--spec-type", speculation]
        self._log_path = log_path
        self._timeout = startup_timeout_s
        self._proc: subprocess.Popen[bytes] | None = None
        self._log_file: IO[bytes] | None = None
        self.load_s: float | None = None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    def __enter__(self) -> Self:
        if self._log_path:
            self._log_file = self._log_path.open("wb")
        t0 = time.perf_counter()
        log.info("starting llama-server: %s", " ".join(self._cmd[1:3]))
        self._proc = subprocess.Popen(
            self._cmd,
            stdin=subprocess.DEVNULL,  # never share ours: live mode waits on it for the signal to stop
            stdout=self._log_file or subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            creationflags=no_window_flags(),  # no console window under the windowed desktop app
        )
        _running.add(self._proc)
        try:
            for attempt in Retrying(
                stop=stop_after_delay(self._timeout),
                wait=wait_fixed(0.25),
                retry=retry_if_exception_type(_NotReadyError),
                reraise=True,
            ):
                with attempt:
                    self._check_ready()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        self.load_s = time.perf_counter() - t0
        log.info("llama-server ready on port %d after %.1f s", self.port, self.load_s)
        return self

    def _check_ready(self) -> None:
        assert self._proc is not None
        if self._proc.poll() is not None:
            raise RuntimeError(f"llama-server exited with code {self._proc.returncode}; see {self._log_path}")
        try:
            ok = httpx.get(f"{self.base_url}/health", timeout=1).status_code == 200
        except httpx.HTTPError as exc:
            raise _NotReadyError from exc
        if not ok:
            raise _NotReadyError

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if self._proc:
            _stop(self._proc)
        if self._log_file:
            self._log_file.close()
            self._log_file = None
