"""Models for batch mode, started lazily and only once per run (one llama-server for all videos)."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path

from ..config import Profile
from ..core.types import Lang
from ..models import CANDIDATES, resolve


class Engines:
    def __init__(self, profile: Profile, allow_download: bool, log_dir: Path) -> None:
        self.profile = profile
        self.allow_download = allow_download
        self.log_dir = log_dir
        self._stack = ExitStack()
        self._translator = None
        self._memory = None
        self._memory_tried = False
        self._stt = None
        self._synth = None

    def __enter__(self) -> "Engines":
        return self

    def __exit__(self, *exc: object) -> None:
        self._stack.close()

    def _server(self, name: str):
        from ..plugins.mt.llama_server import LlamaServer

        c = CANDIDATES[name]
        self.log_dir.mkdir(parents=True, exist_ok=True)
        return self._stack.enter_context(
            LlamaServer(resolve(c, self.allow_download), ctx=8192, log_path=self.log_dir / f"llama-{name}.log"))

    def translator(self):
        if self._translator is None:
            from ..plugins.mt.llama_server import LlamaServerTranslator

            c = CANDIDATES[self.profile.mt]
            self._translator = LlamaServerTranslator(self._server(c.name).base_url, c.prompt)
        return self._translator

    def memory(self):
        """General LLM for the glossary pass; None on profiles without room for it."""
        if not self._memory_tried:
            self._memory_tried = True
            if self.profile.memory_llm:
                from ..plugins.mt.memory_llm import LlamaServerMemory

                self._memory = LlamaServerMemory(self._server(self.profile.memory_llm).base_url)
        return self._memory

    def transcriber(self):
        if self._stt is None:
            from ..plugins.stt.file_transcribers import load

            c = CANDIDATES[self.profile.batch_stt or self.profile.stt]
            stt = load(c, resolve(c, self.allow_download))
            if not hasattr(stt, "transcribe_segments"):
                raise SystemExit(f"{c.name} cannot produce timestamps; set batch_stt to a Whisper model")
            self._stt = stt
        return self._stt

    def synth(self, target: Lang):
        check_speech_supported(target)
        if self._synth is None:
            from ..plugins.tts.vieneu import VieneuSynth

            resolve(CANDIDATES[self.profile.tts["vi"]], self.allow_download)
            self._synth = VieneuSynth(precision=self.profile.tts_precision)
        return self._synth


def check_speech_supported(target: Lang) -> None:
    if target is not Lang.VI:
        raise SystemExit(f"Voice-over into {target.value} is not available yet (only vi via VieNeu-TTS); "
                         "use --to text for this language.")
