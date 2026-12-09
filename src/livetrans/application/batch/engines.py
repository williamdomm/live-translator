"""Models for batch mode, started lazily and only once per run (one llama-server for all videos)."""

from __future__ import annotations

import logging
from contextlib import ExitStack
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from livetrans.config.catalog import CANDIDATES, resolve
from livetrans.config.profiles import Profile
from livetrans.domain.types import Lang, Style
from livetrans.errors import ModelNotAvailableError, UnsupportedError

log = logging.getLogger(__name__)


def check_speech_supported(target: Lang) -> None:
    if target is not Lang.VI:
        raise UnsupportedError(
            f"Voice-over into {target.value} is not available yet (only vi via VieNeu-TTS); "
            "use --to text for this language."
        )


class Engines:
    def __init__(
        self, profile: Profile, allow_download: bool, log_dir: Path, style: Style = Style.NATURAL
    ) -> None:
        self.profile = profile
        self.style = style
        self.allow_download = allow_download
        self.log_dir = log_dir
        self._stack = ExitStack()
        self._translator: Any = None
        self._memory: Any = None
        self._memory_tried = False
        self._stt: Any = None
        self._synth: Any = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self._stack.close()

    def _server(self, name: str) -> Any:
        from livetrans.adapters.llm.server import LlamaServer

        c = CANDIDATES[name]
        self.log_dir.mkdir(parents=True, exist_ok=True)
        return self._stack.enter_context(
            LlamaServer(
                resolve(c, self.allow_download), ctx=8192, log_path=self.log_dir / f"llama-{name}.log"
            )
        )

    def translator(self) -> Any:
        if self._translator is None:
            from livetrans.adapters.llm.translator import LlamaTranslator
            from livetrans.application.llm_servers import translation_server

            c = CANDIDATES[self.profile.mt]
            server = self._stack.enter_context(
                translation_server(self.profile, self.allow_download, self.log_dir)
            )
            self._translator = LlamaTranslator(server.base_url, c.prompt, style=self.style)
        return self._translator

    def memory(self) -> Any:
        """General LLM for the glossary pass; None on profiles without room for it."""
        if not self._memory_tried:
            self._memory_tried = True
            if self.profile.memory_llm:
                from livetrans.adapters.llm.memory import LlamaMemory

                try:
                    self._memory = LlamaMemory(self._server(self.profile.memory_llm).base_url)
                except ModelNotAvailableError as exc:  # optional helper: translate without it
                    log.info("optional glossary/summary model not on disk (%s); translating without it", exc)
        return self._memory

    def transcriber(self) -> Any:
        if self._stt is None:
            from livetrans.adapters.stt.factory import load

            c = CANDIDATES[self.profile.batch_stt]
            stt = load(c, resolve(c, self.allow_download))
            if not hasattr(stt, "transcribe_segments"):
                raise UnsupportedError(
                    f"{c.name} cannot produce timestamps; use a Whisper model for batch_stt"
                )
            self._stt = stt
        return self._stt

    def release_transcriber(self) -> None:
        """Free speech recognition before translation: on a 16 GB Mac, Whisper turbo (~3 GB while
        running) plus Hy-MT3-7B (~5.5 GB) plus a browser is enough to run out of memory."""
        if self._stt is not None and hasattr(self._stt, "release"):
            self._stt.release()
        self._stt = None

    def synth(self, target: Lang) -> Any:
        check_speech_supported(target)
        if self._synth is None:
            from livetrans.adapters.tts.vieneu import VieneuSynth

            resolve(CANDIDATES[self.profile.tts["vi"]], self.allow_download)
            self._synth = VieneuSynth(precision=self.profile.tts_precision)
        return self._synth
