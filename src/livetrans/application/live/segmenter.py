"""Cut a live audio stream into utterances with a VAD, then transcribe each one.

Implements the SpeechRecognizer port. An utterance ends after `min_silence_s` of non-speech (or at
`max_utterance_s`, so a monologue over music still produces lines). Each finished utterance is
transcribed in a worker thread while capture continues.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from itertools import count

import numpy as np

from livetrans.application.live.echo import EchoGate
from livetrans.domain.ports import ArrayTranscriber, FloatArray, VoiceActivityDetector
from livetrans.domain.types import AudioChunk, Lang, Segment, now

log = logging.getLogger(__name__)
SR = 16_000


class VadSegmenter:
    def __init__(
        self,
        vad: VoiceActivityDetector,
        stt: ArrayTranscriber,
        *,
        language: Lang | None = None,
        threshold: float = 0.5,
        min_silence_s: float = 0.45,
        min_speech_s: float = 0.3,
        max_utterance_s: float = 12.0,
        pad_s: float = 0.2,
        gate: EchoGate | None = None,
    ) -> None:
        self.vad, self.stt, self.language = vad, stt, language
        self.threshold = threshold
        self.min_silence = int(min_silence_s * SR)
        self.min_speech = int(min_speech_s * SR)
        self.max_len = int(max_utterance_s * SR)
        self.pad = int(pad_s * SR)
        self.gate = gate
        self._ids = count()

    def utterances(
        self, frames: list[tuple[FloatArray, bool]]
    ) -> tuple[list[FloatArray], list[tuple[FloatArray, bool]]]:
        """Pure state machine over (frame, is_speech) pairs: returns finished utterances and the frames to
        keep for the next call. Kept separate from I/O so it can be tested directly."""
        done: list[FloatArray] = []
        start = None
        silence = 0
        for i, (_, speech) in enumerate(frames):
            if speech:
                start = i if start is None else start
                silence = 0
            elif start is not None:
                silence += len(frames[i][0])
            if start is None:
                continue
            length = sum(len(f) for f, _ in frames[start : i + 1])
            if silence >= self.min_silence or length >= self.max_len:
                pad_frames = max(1, self.pad // max(1, len(frames[0][0])))
                lo = max(0, start - pad_frames)
                audio = np.concatenate([f for f, _ in frames[lo : i + 1]])
                if length - silence >= self.min_speech:
                    done.append(audio)
                frames = frames[i + 1 :]
                more, frames = self.utterances(frames)
                return done + more, frames
        if start is None:  # keep only a little pre-roll while nobody speaks
            keep = max(1, self.pad // max(1, len(frames[0][0]))) if frames else 0
            frames = frames[-keep:] if keep else []
        return done, frames

    async def transcribe(self, audio: AsyncIterator[AudioChunk]) -> AsyncIterator[Segment]:
        n = self.vad.frame_samples
        pending = np.zeros(0, dtype=np.float32)
        frames: list[tuple[FloatArray, bool]] = []
        async for chunk in audio:
            if self.gate is not None and self.gate.active:
                pending, frames = np.zeros(0, dtype=np.float32), []
                continue
            pending = np.concatenate([pending, np.asarray(chunk.samples, dtype=np.float32)])
            while len(pending) >= n:
                frame, pending = pending[:n], pending[n:]
                frames.append((frame, self.vad.speech_probability(frame) >= self.threshold))
            finished, frames = self.utterances(frames)
            for utt in finished:
                seg = await self._recognize(utt)
                if seg is not None:
                    yield seg

    async def _recognize(self, utterance: FloatArray) -> Segment | None:
        ended = now()
        lang = self.language.value if self.language else None
        text, detected = await asyncio.to_thread(self.stt.transcribe_array, utterance, lang)
        text = " ".join(text.split())
        if not text:
            return None
        try:
            src = Lang(detected) if detected else self.language
        except ValueError:
            log.debug("ignoring utterance in unsupported language %s", detected)
            return None
        seg = Segment(next(self._ids), text, src_lang=src, duration_s=len(utterance) / SR)
        seg.marks["source"] = ended
        return seg
