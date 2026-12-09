"""Whisper speech recognition: mlx-whisper on Apple Silicon, faster-whisper (CTranslate2) elsewhere.

Both implement the three STT ports: a live utterance (array), a whole file with timestamps (batch, read
in ~10-minute pieces to bound memory: see pieces.py) and a file to plain text (benchmark).
"""

from __future__ import annotations

import re
from typing import Any

from livetrans.adapters.stt.pieces import transcribe_in_pieces
from livetrans.domain.ports import FloatArray, TimedText

NO_SPEECH_MAX = 0.6  # drop segments Whisper itself thinks are not speech (music, effects)
# Whisper's own fallback thresholds: below this average log-probability or above this compression ratio
# a segment is usually invented text over music / effects ("Star Wars", "Thanks for watching").
AVG_LOGPROB_MIN = -1.0
COMPRESSION_MAX = 2.4


# Credits Whisper learned from subtitle files and writes over music or silence, often confidently enough
# to pass the thresholds ("Transcribed by ESO. Translated by —" appeared at the end of a quiet stretch).
_CREDITS = re.compile(
    r"^\W*((transcri|subtit|caption|translat|sync)\w*\s+(by|from)\b|thanks? (you )?for watching|"
    r"please subscribe|amara\.org|字幕|ご視聴ありがとう)",
    re.IGNORECASE,
)


def keep_segment(no_speech_prob: float, avg_logprob: float, compression_ratio: float, text: str = "") -> bool:
    return (
        no_speech_prob < NO_SPEECH_MAX
        and avg_logprob > AVG_LOGPROB_MIN
        and compression_ratio < COMPRESSION_MAX
        and not _CREDITS.search(text)
    )


SAMPLE_RATE = 16_000


def load_audio_16k(path: str) -> FloatArray:
    """Decode a file to 16 kHz mono float32 ourselves: mlx-whisper would shell out to a system `ffmpeg`,
    which the app does not require (batch mode extracts 16 kHz WAV with the bundled ffmpeg)."""
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    if sr != SAMPLE_RATE:
        import soxr

        mono = soxr.resample(mono, sr, SAMPLE_RATE)
    return np.ascontiguousarray(mono, dtype=np.float32)


class MlxWhisper:
    def __init__(self, repo: str) -> None:
        import mlx_whisper

        self._mlx = mlx_whisper
        self.repo = repo

    def _run(self, audio: str | FloatArray, language: str | None) -> dict[str, Any]:
        result: dict[str, Any] = self._mlx.transcribe(
            load_audio_16k(audio) if isinstance(audio, str) else audio,
            path_or_hf_repo=self.repo,
            language=language,
            condition_on_previous_text=False,  # limits runaway repetition on film audio
            verbose=None,  # no tqdm bar / printed transcript: callers show their own progress
        )
        return result

    def release(self) -> None:
        """Free the weights: mlx-whisper caches the model in a module-level holder."""
        import gc
        import importlib

        import mlx.core as mx

        holder = importlib.import_module("mlx_whisper.transcribe").ModelHolder
        holder.model = None
        holder.model_path = None
        gc.collect()
        mx.clear_cache()

    def transcribe_array(self, audio: FloatArray, language: str | None) -> tuple[str, str | None]:
        r = self._run(audio, language)
        return r.get("text", "").strip(), r.get("language")

    def transcribe_file(self, path: str, language: str | None) -> str:
        return str(self._run(path, language).get("text", "")).strip()

    def transcribe_segments(self, path: str, language: str | None) -> tuple[list[TimedText], str | None]:
        return transcribe_in_pieces(path, self._timed, language)

    def _timed(self, audio: FloatArray, language: str | None) -> tuple[list[TimedText], str | None]:
        import mlx.core as mx

        r = self._run(audio, language)
        # MLX keeps freed buffers for reuse; across 10-minute pieces that cache grew by ~0.5 GB per piece
        mx.clear_cache()
        segs = [
            (float(s["start"]), float(s["end"]), s["text"].strip())
            for s in r.get("segments", [])
            if s.get("text", "").strip()
            and keep_segment(
                s.get("no_speech_prob", 0),
                s.get("avg_logprob", 0),
                s.get("compression_ratio", 1),
                s["text"],
            )
        ]
        return segs, r.get("language")


class FasterWhisper:
    def __init__(self, repo: str, *, device: str = "cpu", compute_type: str = "int8") -> None:
        from faster_whisper import WhisperModel

        self.model: Any = WhisperModel(repo, device=device, compute_type=compute_type)

    def release(self) -> None:
        import gc

        self.model = None
        gc.collect()

    def _segments(self, audio: str | FloatArray, language: str | None, vad: bool) -> tuple[list[Any], Any]:
        segments, info = self.model.transcribe(
            audio, language=language, vad_filter=vad, condition_on_previous_text=False
        )
        return list(segments), info

    def transcribe_array(self, audio: FloatArray, language: str | None) -> tuple[str, str | None]:
        segs, info = self._segments(audio, language, vad=False)  # already cut by our own VAD
        return " ".join(s.text.strip() for s in segs if s.no_speech_prob < NO_SPEECH_MAX), info.language

    def transcribe_file(self, path: str, language: str | None) -> str:
        segs, _ = self._segments(path, language, vad=True)
        return " ".join(s.text.strip() for s in segs)

    def transcribe_segments(self, path: str, language: str | None) -> tuple[list[TimedText], str | None]:
        return transcribe_in_pieces(path, self._timed, language)

    def _timed(self, audio: FloatArray, language: str | None) -> tuple[list[TimedText], str | None]:
        segs, info = self._segments(audio, language, vad=True)
        return (
            [
                (float(s.start), float(s.end), s.text.strip())
                for s in segs
                if s.text.strip()
                and keep_segment(s.no_speech_prob, s.avg_logprob, s.compression_ratio, s.text)
            ],
            info.language,
        )
