"""Ports (interfaces) between the application and its adapters.

The application layer depends only on these protocols; every model, OS API or library sits behind one,
so it can be swapped per platform/profile and replaced by a fake in tests.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt

from livetrans.domain.context import ContextPack
from livetrans.domain.speech_timing import Word
from livetrans.domain.types import AudioChunk, Lang, Segment

FloatArray = npt.NDArray[np.float32]
TimedText = tuple[float, float, str]  # start s, end s, text


# ---- sources -----------------------------------------------------------------------------
@runtime_checkable
class AudioSource(Protocol):
    """System-output (loopback) audio as 16 kHz mono float32 chunks."""

    def stream(self) -> AsyncIterator[AudioChunk]: ...


@runtime_checkable
class TextSource(Protocol):
    """Subtitle lines appearing over time: screen OCR, browser extension, subtitle file."""

    def stream(self) -> AsyncIterator[Segment]: ...


@runtime_checkable
class SpeechRecognizer(Protocol):
    """Audio stream -> source-language segments (VAD-segmented)."""

    def transcribe(self, audio: AsyncIterator[AudioChunk]) -> AsyncIterator[Segment]: ...


# ---- models ------------------------------------------------------------------------------
@runtime_checkable
class Translator(Protocol):
    def translate(self, seg: Segment, target: Lang, ctx: ContextPack) -> AsyncIterator[str]:
        """Yield the translation incrementally (token stream)."""
        ...


class ArrayTranscriber(Protocol):
    """One utterance (16 kHz mono float32) -> (text, detected language code)."""

    def transcribe_array(self, audio: FloatArray, language: str | None) -> tuple[str, str | None]: ...


class FileTranscriber(Protocol):
    def transcribe_file(self, path: str, language: str | None) -> str: ...


class WordRecognizer(Protocol):
    """Batch mode: one chunk of detected speech -> timed words; and the language of a stretch of speech."""

    def transcribe_words(
        self, audio: FloatArray, language: str | None, *, word_level: bool = True
    ) -> tuple[list[Word], str | None]: ...

    def detect_language(self, audio: FloatArray) -> dict[str, float]: ...


class Synthesizer(Protocol):
    sample_rate: int

    def synthesize(self, text: str) -> tuple[FloatArray, float | None]:
        """Return (audio, seconds to first audio chunk if the engine streams, else None)."""
        ...


class VoiceActivityDetector(Protocol):
    frame_samples: int  # 16 kHz samples per call

    def speech_probability(self, frame: FloatArray) -> float: ...


class OcrEngine(Protocol):
    def read(self, image_rgb: npt.NDArray[np.uint8]) -> str:
        """All text in the image, top to bottom, joined with spaces ('' when there is none)."""
        ...


# ---- sinks -------------------------------------------------------------------------------
@runtime_checkable
class TextSink(Protocol):
    """Overlay window (or console in tests)."""

    async def show(self, seg: Segment) -> None: ...


@runtime_checkable
class SpeechSink(Protocol):
    """TTS + playback (with ducking of the original audio)."""

    async def speak(self, seg: Segment) -> None: ...
