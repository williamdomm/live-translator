"""Whisper speech recognition: mlx-whisper on Apple Silicon, faster-whisper (CTranslate2) elsewhere.

Both implement the STT ports: a live utterance (array), a chunk of detected speech with word timestamps
(batch, see application/batch/transcribe.py) and a file to plain text (benchmark).
"""

from __future__ import annotations

import re
from typing import Any

from livetrans.domain.ports import FloatArray
from livetrans.domain.speech_timing import Word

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


def keep_detected_speech(
    no_speech_prob: float, avg_logprob: float, compression_ratio: float, text: str
) -> bool:
    """For audio a voice-activity detector already marked as speech. Short shouts ("Run!") often get a low
    log-probability, so a segment is dropped for silence only when both signals agree, as Whisper itself
    does; looping text and learned credit lines are always dropped."""
    silent = no_speech_prob > NO_SPEECH_MAX and avg_logprob < AVG_LOGPROB_MIN
    return not silent and compression_ratio < COMPRESSION_MAX and not _CREDITS.search(text)


# Whisper's Chinese output mixes Simplified and Traditional characters; a Simplified prompt keeps it in one.
PROMPTS = {"zh": "以下是普通话的句子。"}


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

    def transcribe_words(
        self, audio: FloatArray, language: str | None, *, word_level: bool = True
    ) -> tuple[list[Word], str | None]:
        """One chunk of detected speech -> timed words (seconds from the chunk start). Without `word_level`
        each Whisper segment comes back as one 'word' (faster; timing then rests on segment times)."""
        import mlx.core as mx

        r: dict[str, Any] = self._mlx.transcribe(
            audio,
            path_or_hf_repo=self.repo,
            language=language,
            condition_on_previous_text=False,
            word_timestamps=word_level,
            initial_prompt=PROMPTS.get(language or ""),
            verbose=None,
        )
        mx.clear_cache()
        words: list[Word] = []
        for seg in r.get("segments", []):
            meta = (seg.get("no_speech_prob", 0), seg.get("avg_logprob", 0), seg.get("compression_ratio", 1))
            if not keep_detected_speech(*meta, seg.get("text", "")):
                continue
            if word_level:
                words += [
                    Word(float(w["start"]), float(w["end"]), str(w["word"])) for w in seg.get("words", [])
                ]
            elif seg.get("text", "").strip():
                words.append(Word(float(seg["start"]), float(seg["end"]), " " + seg["text"].strip()))
        return words, r.get("language")

    def detect_language(self, audio: FloatArray) -> dict[str, float]:
        """Language probabilities for up to 30 s of speech (Whisper's own detector, no transcription)."""
        import importlib

        import mlx.core as mx
        from mlx_whisper.audio import N_FRAMES, N_SAMPLES, log_mel_spectrogram, pad_or_trim

        model = importlib.import_module("mlx_whisper.transcribe").ModelHolder.get_model(self.repo, mx.float16)
        mel = log_mel_spectrogram(audio, n_mels=model.dims.n_mels, padding=N_SAMPLES)
        _, probs = model.detect_language(pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16))
        return {str(k): float(v) for k, v in dict(probs).items()}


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

    def transcribe_words(
        self, audio: FloatArray, language: str | None, *, word_level: bool = True
    ) -> tuple[list[Word], str | None]:
        """One chunk of detected speech -> timed words (seconds from the chunk start); see MlxWhisper."""
        segments, info = self.model.transcribe(
            audio,
            language=language,
            vad_filter=False,  # the chunk is already detected speech
            condition_on_previous_text=False,
            word_timestamps=word_level,
            initial_prompt=PROMPTS.get(language or ""),
        )
        words: list[Word] = []
        for seg in segments:
            if not keep_detected_speech(seg.no_speech_prob, seg.avg_logprob, seg.compression_ratio, seg.text):
                continue
            if word_level:
                words += [Word(float(w.start), float(w.end), w.word) for w in seg.words or []]
            elif seg.text.strip():
                words.append(Word(float(seg.start), float(seg.end), " " + seg.text.strip()))
        return words, info.language

    def detect_language(self, audio: FloatArray) -> dict[str, float]:
        _, _, probs = self.model.detect_language(audio)
        return {str(k): float(v) for k, v in probs}
