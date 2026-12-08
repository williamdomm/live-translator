"""Plugin contracts. Every model/OS-specific piece implements one of these."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from .context import ContextPack
from .types import AudioChunk, Lang, Segment


@runtime_checkable
class AudioSource(Protocol):
    """System-output (loopback) audio, excluding this app's own playback."""

    def stream(self) -> AsyncIterator[AudioChunk]: ...


@runtime_checkable
class TextSource(Protocol):
    """On-screen subtitles: screen-region OCR, browser extension, or subtitle file."""

    def stream(self) -> AsyncIterator[Segment]: ...


@runtime_checkable
class SpeechRecognizer(Protocol):
    """VAD-segmented audio -> source-language segments (partials allowed)."""

    def transcribe(self, audio: AsyncIterator[AudioChunk]) -> AsyncIterator[Segment]: ...


@runtime_checkable
class Translator(Protocol):
    def translate(self, seg: Segment, target: Lang, ctx: ContextPack) -> AsyncIterator[str]:
        """Yield the translation incrementally (token stream)."""
        ...


@runtime_checkable
class TextSink(Protocol):
    """Overlay window (or console in tests)."""

    async def show(self, seg: Segment) -> None: ...


@runtime_checkable
class SpeechSink(Protocol):
    """TTS + playback (with ducking of the original audio)."""

    async def speak(self, seg: Segment) -> None: ...
