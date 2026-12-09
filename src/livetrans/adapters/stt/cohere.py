"""Cohere Transcribe 2 Nano through transformers (usage from its model card).

A 450M Conformer encoder-decoder: unlike Whisper it does not pad every input to a 30 s window, so a
1-2 s film line costs proportionally little. Covers vi / en / ja / zh. Runs on Apple GPUs (MPS), CUDA
and plain CPU, so the same adapter serves macOS and Windows.
"""

from __future__ import annotations

from typing import Any

from livetrans.domain.ports import FloatArray
from livetrans.domain.text import detect_lang


class CohereTranscriber:
    def __init__(self, repo: str, transcript_mode: str = "clean", device: str | None = None) -> None:
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        self.processor = AutoProcessor.from_pretrained(repo)
        self.model = AutoModelForSpeechSeq2Seq.from_pretrained(repo, device_map=device or "auto")
        self.mode = transcript_mode

    def _generate(self, audio: Any, language: str | None) -> tuple[str, str | None]:
        import torch

        inputs = self.processor.apply_transcription_request(
            audio, language=language, transcript_mode=self.mode
        ).to(self.model.device, dtype=self.model.dtype)
        with torch.inference_mode():
            out = self.model.generate(**inputs)
        sequences = out.sequences if hasattr(out, "sequences") else out
        text: str = self.processor.decode(
            sequences, skip_special_tokens=True, audio_chunk_index=inputs["audio_chunk_index"]
        )[0]
        text = " ".join(text.split())
        # With language=None the model detects the language internally but emits no label
        # (<|unklang|>), so name it from the script of the transcript.
        detected = language or (detect_lang(text).value if text else None)
        return text, detected

    def transcribe_array(self, audio: FloatArray, language: str | None) -> tuple[str, str | None]:
        return self._generate(audio, language)

    def transcribe_file(self, path: str, language: str | None) -> str:
        return self._generate(path, language)[0]
