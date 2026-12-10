"""Qwen3-ASR through transformers, with Qwen3-ForcedAligner for word timestamps.

Qwen3-ASR (0.6B / 1.7B, Apache-2.0) is markedly more accurate than Whisper on Chinese and much more robust
to noise and music in the Qwen team's published tables. It covers vi / en / ja / zh. The forced aligner
places each recognized word in time; it covers Chinese, English and Japanese, not Vietnamese, so a
Vietnamese chunk comes back as one timed 'word' spanning the chunk. Runs on Apple GPUs (MPS), CUDA and
plain CPU through PyTorch, so the same adapter serves macOS and Windows.
"""

from __future__ import annotations

from typing import Any

from livetrans.domain.ports import FloatArray
from livetrans.domain.speech_timing import Word

SR = 16_000
ALIGNED = {"zh", "en", "ja"}


def _device() -> str:
    import torch

    if torch.backends.mps.is_available():
        return "mps"
    return "cuda" if torch.cuda.is_available() else "cpu"


def attach_text(transcript: str, aligned: list[dict[str, Any]], offset: float = 0.0) -> list[Word]:
    """The aligner returns bare words (punctuation and spaces dropped); give them back their text so joining
    the words reproduces the transcript: punctuation right after a word stays with it ("Run!"), and the
    space before a word starts that word (" Get")."""
    spans: list[tuple[int, int, dict[str, Any]]] = []
    pos = 0
    for item in aligned:
        found = transcript.find(item["text"], pos)
        if found >= 0:
            spans.append((found, found + len(item["text"]), item))
            pos = found + len(item["text"])
    words: list[Word] = []
    cursor = 0
    for k, (_, stop, item) in enumerate(spans):
        if k + 1 == len(spans):
            end = len(transcript)
        else:  # the characters right after the word, up to the next space, belong to it
            gap = transcript[stop : spans[k + 1][0]]
            end = stop + next((n for n, ch in enumerate(gap) if ch.isspace()), len(gap))
        words.append(Word(offset + item["start_time"], offset + item["end_time"], transcript[cursor:end]))
        cursor = end
    return words


class QwenAsr:
    def __init__(self, repo: str, aligner_repo: str | None = None, device: str | None = None) -> None:
        import torch
        from transformers import (
            AutoProcessor,
            Qwen3ASRForConditionalGeneration,
            Qwen3ASRForTokenClassification,
        )

        self.device = device or _device()
        self.dtype = torch.float32 if self.device == "cpu" else torch.bfloat16
        self.processor = AutoProcessor.from_pretrained(repo)
        model: Any = Qwen3ASRForConditionalGeneration.from_pretrained(repo, dtype=self.dtype)
        self.model: Any = model.to(self.device)
        self.aligner: Any = None
        if aligner_repo:
            self.aligner_processor = AutoProcessor.from_pretrained(aligner_repo)
            aligner: Any = Qwen3ASRForTokenClassification.from_pretrained(aligner_repo, dtype=self.dtype)
            self.aligner = aligner.to(self.device)
        from transformers.models.qwen3_asr.processing_qwen3_asr import LANGUAGE_CODE_TO_NAME

        self._codes = {name.lower(): code for code, name in LANGUAGE_CODE_TO_NAME.items()}

    def release(self) -> None:
        import gc

        self.model = self.aligner = None
        gc.collect()

    def _asr(self, audio: FloatArray, language: str | None) -> tuple[str, str | None]:
        import torch

        inputs = self.processor.apply_transcription_request(audio, language=language).to(
            self.device, dtype=self.dtype
        )
        with torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=448, do_sample=False)
        parsed = self.processor.decode(out[0, inputs["input_ids"].shape[1] :], return_format="parsed")
        if language:  # forced: the output is the transcription only
            return str(parsed["transcription"]).strip(), language
        name = (parsed.get("language") or "").lower()
        return str(parsed["transcription"]).strip(), self._codes.get(name)

    def _align(self, audio: FloatArray, text: str) -> list[dict[str, Any]]:
        import torch

        inputs, word_lists = self.aligner_processor.prepare_forced_aligner_inputs(audio, text)
        inputs = inputs.to(self.device, dtype=self.dtype)
        with torch.inference_mode():
            logits = self.aligner(**inputs).logits
        result: list[dict[str, Any]] = self.aligner_processor.decode_forced_alignment(
            logits, inputs["input_ids"], word_lists, self.aligner.config.timestamp_token_id
        )[0]
        return result

    def transcribe_array(self, audio: FloatArray, language: str | None) -> tuple[str, str | None]:
        return self._asr(audio, language)

    def transcribe_words(
        self, audio: FloatArray, language: str | None, *, word_level: bool = True
    ) -> tuple[list[Word], str | None]:
        text, lang = self._asr(audio, language)
        if not text:
            return [], lang
        if word_level and self.aligner is not None and (lang or "") in ALIGNED:
            words = attach_text(text, self._align(audio, text))
            if words:
                return words, lang
        return [Word(0.0, len(audio) / SR, text)], lang

    def detect_language(self, audio: FloatArray) -> dict[str, float]:
        _, lang = self._asr(audio, None)
        return {lang: 1.0} if lang else {}
