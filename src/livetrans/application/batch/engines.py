"""Models for batch mode, started lazily and only once per run (one llama-server for all videos)."""

from __future__ import annotations

import logging
from contextlib import ExitStack
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from livetrans.config.catalog import CANDIDATES, cached_repos, is_on_disk, resolve
from livetrans.config.profiles import Profile, batch_recognizer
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
    """The heavy models of a batch run, loaded when a step first needs them.

    Normally one group is in memory at a time: speech recognition, translation (with the optional glossary
    LLM), or voice-over. Asking for one frees the others, so a multi-video run never holds VieNeu next
    to the translation model, nor Whisper unless the profile overlaps recognition and translation
    (measured on an M1: Whisper 2.5 GB, VieNeu up to 3.7 GB while speaking, Hy-MT3-7B's server 1.2 GB
    on top of its memory-mapped weights). Reloading costs seconds; the weights stay in the OS file cache.
    """

    def __init__(
        self, profile: Profile, allow_download: bool, log_dir: Path, style: Style = Style.NATURAL
    ) -> None:
        self.profile = profile
        self.style = style
        self.allow_download = allow_download
        self.log_dir = log_dir
        self._llm_stack = ExitStack()  # llama-server processes of the translation group
        self._translator: Any = None
        self._memory: Any = None
        self._memory_tried = False
        self._stt: Any = None
        self._stt_name: str | None = None
        self._synth: Any = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.release_all()

    # ------------------------------------------------------------------ lifetimes
    def release_transcriber(self) -> None:
        if self._stt is not None and hasattr(self._stt, "release"):
            self._stt.release()
        if self._stt is not None:
            self._stt = self._stt_name = None
            _collect()

    def release_translator(self) -> None:
        if self._translator is not None or self._memory is not None:
            self._llm_stack.close()  # stops the llama-server processes
            self._llm_stack = ExitStack()
            self._translator = self._memory = None
            self._memory_tried = False

    def release_synth(self) -> None:
        if self._synth is not None:
            if hasattr(self._synth, "release"):
                self._synth.release()
            self._synth = None
            _collect()

    def release_all(self) -> None:
        self.release_transcriber()
        self.release_translator()
        self.release_synth()

    def _only(self, group: str) -> None:
        """Free the other groups; a profile that overlaps the stages keeps recognition and translation
        loaded together (sized to the machine's memory in profiles.fit_to)."""
        together = self.profile.overlap_stages and group in ("stt", "mt")
        if group != "stt" and not together:
            self.release_transcriber()
        if group != "mt" and not together:
            self.release_translator()
        if group != "tts":
            self.release_synth()

    # ------------------------------------------------------------------ models
    def _server(self, name: str) -> Any:
        from livetrans.adapters.llm.server import LlamaServer

        c = CANDIDATES[name]
        self.log_dir.mkdir(parents=True, exist_ok=True)
        return self._llm_stack.enter_context(
            LlamaServer(
                resolve(c, self.allow_download),
                ctx=self.profile.llm_ctx,
                kv_cache_type=self.profile.kv_cache_type,
                log_path=self.log_dir / f"llama-{name}.log",
            )
        )

    def translator(self) -> Any:
        self._only("mt")
        if self._translator is None:
            from livetrans.adapters.llm.translator import LlamaTranslator
            from livetrans.application.llm_servers import translation_server

            c = CANDIDATES[self.profile.mt]
            server = self._llm_stack.enter_context(
                translation_server(
                    self.profile,
                    self.allow_download,
                    self.log_dir,
                    slots=self.profile.mt_slots,
                    # recognition shares the processor while translation runs: keep the server off it
                    cpu_threads=2 if self.profile.overlap_stages else None,
                )
            )
            self._translator = LlamaTranslator(server.base_url, c.prompt, style=self.style)
        return self._translator

    def memory(self) -> Any:
        """General LLM for the glossary pass; None on profiles without room for it."""
        self._only("mt")
        if not self._memory_tried:
            self._memory_tried = True
            if self.profile.memory_llm:
                from livetrans.adapters.llm.memory import LlamaMemory

                try:
                    self._memory = LlamaMemory(self._server(self.profile.memory_llm).base_url)
                except ModelNotAvailableError as exc:  # optional helper: translate without it
                    log.info("optional glossary/summary model not on disk (%s); translating without it", exc)
        return self._memory

    def transcriber(self, language: str | None = None) -> Any:
        """The batch recognizer for a film language; without one, the recognizer used to detect it (the
        profile's default if it is on disk, else one that is). Switching releases the previous one."""
        self._only("stt")
        name = batch_recognizer(self.profile, language) if language else self._detector()
        if self._stt is not None and name != self._stt_name:
            self.release_transcriber()
        if self._stt is None:
            from livetrans.adapters.stt.factory import load

            c = CANDIDATES[name]
            stt = load(c, resolve(c, self.allow_download), allow_download=self.allow_download)
            if not hasattr(stt, "transcribe_words"):
                raise UnsupportedError(f"{c.name} cannot produce timestamps; use another model for batch_stt")
            self._stt, self._stt_name = stt, name
        return self._stt

    @property
    def transcriber_name(self) -> str | None:
        return self._stt_name

    def _detector(self) -> str:
        if self._stt_name:  # whichever is loaded can detect the language
            return self._stt_name
        options = [self.profile.batch_stt, *self.profile.batch_stt_by_lang.values()]
        cached = cached_repos()
        return next((n for n in options if is_on_disk(CANDIDATES[n], cached)), self.profile.batch_stt)

    def synth(self, target: Lang) -> Any:
        check_speech_supported(target)
        self._only("tts")
        if self._synth is None:
            from livetrans.adapters.tts.vieneu import VieneuSynth

            resolve(CANDIDATES[self.profile.tts["vi"]], self.allow_download)
            self._synth = VieneuSynth(precision=self.profile.tts_precision)
        return self._synth


def _collect() -> None:
    """Return freed model memory to the OS now rather than at some later collection."""
    import gc

    gc.collect()
