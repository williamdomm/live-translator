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
        partial_every_s: float | None = None,
        min_partial_s: float = 1.0,
    ) -> None:
        """`partial_every_s`: while someone is still speaking, transcribe what was said so far this
        often and emit it as a non-final Segment (same id as the final line). The interval stretches to
        1.5x the last partial's compute time, so a slow CPU (Windows 940MX laptop) never falls behind."""
        self.vad, self.stt, self.language = vad, stt, language
        self.threshold = threshold
        self.min_silence = int(min_silence_s * SR)
        self.min_speech = int(min_speech_s * SR)
        self.max_len = int(max_utterance_s * SR)
        self.pad = int(pad_s * SR)
        self.gate = gate
        self.partial_every_s = partial_every_s
        self.min_partial = int(min_partial_s * SR)
        self._ids = count()
        self._utt_id: int | None = None
        self._utt_started = 0.0
        self._last_partial_len = 0
        self._partial_cost_s = 0.0
        self._clock = 0.0  # audio time (capture clock) at the end of the last chunk read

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
            samples = np.asarray(chunk.samples, dtype=np.float32)
            pending = np.concatenate([pending, samples])
            dur = len(samples) / chunk.sample_rate
            # audio clock: capture timestamps, but never slower than the audio itself
            self._clock = max(self._clock + dur, chunk.t_captured + dur)
            while len(pending) >= n:
                frame, pending = pending[:n], pending[n:]
                frames.append((frame, self.vad.speech_probability(frame) >= self.threshold))
            finished, frames = self.utterances(frames)
            for utt in finished:
                seg = await self._recognize(utt, final=True)
                if seg is not None:
                    yield seg
            if not any(speech for _, speech in frames):
                self._utt_id = None  # a too-short blip was dropped: its id/start must not leak forward
            else:  # an utterance is in progress
                if self._utt_id is None:
                    start = next(i for i, (_, speech) in enumerate(frames) if speech)
                    began = self._clock - sum(len(f) for f, _ in frames[start:]) / SR
                    self._utt_id, self._utt_started, self._last_partial_len = next(self._ids), began, 0
                partial = await self._maybe_partial(frames)
                if partial is not None:
                    yield partial
        # the source ended while someone was speaking: their last line has no silence after it
        voiced = [i for i, (_, speech) in enumerate(frames) if speech]
        if voiced:
            last = np.concatenate([f for f, _ in frames[voiced[0] : voiced[-1] + 1]])
            if len(last) >= self.min_speech and (seg := await self._recognize(last, final=True)):
                yield seg

    async def _maybe_partial(self, frames: list[tuple[FloatArray, bool]]) -> Segment | None:
        if self.partial_every_s is None:
            return None
        start = next(i for i, (_, speech) in enumerate(frames) if speech)
        length = sum(len(f) for f, _ in frames[start:])
        interval = int(max(self.partial_every_s, 1.5 * self._partial_cost_s) * SR)
        if length < self.min_partial or length - self._last_partial_len < interval:
            return None
        self._last_partial_len = length
        t0 = now()
        seg = await self._recognize(np.concatenate([f for f, _ in frames[start:]]), final=False)
        self._partial_cost_s = now() - t0
        return seg

    async def _recognize(self, utterance: FloatArray, *, final: bool) -> Segment | None:
        # Times are audio times: a final line ended when its trailing silence began, so latencies
        # measured from here include VAD, queueing and any backlog, as the viewer experiences them.
        ended = self._clock - (self.min_silence / SR if final else 0.0)
        utt_id = self._utt_id if self._utt_id is not None else next(self._ids)
        started = self._utt_started if self._utt_id is not None else ended - len(utterance) / SR
        if final:
            self._utt_id = None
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
        seg = Segment(utt_id, text, src_lang=src, is_final=final, duration_s=len(utterance) / SR)
        seg.marks["source"] = ended
        seg.marks["speech_start"] = started
        return seg
