"""Cohere Transcribe 2 Nano through transformers (usage from its model card). Benchmark only."""

from __future__ import annotations


class CohereTranscriber:
    def __init__(self, repo: str, transcript_mode: str = "clean") -> None:
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        self.processor = AutoProcessor.from_pretrained(repo)
        self.model = AutoModelForSpeechSeq2Seq.from_pretrained(repo, device_map="auto")
        self.mode = transcript_mode

    def transcribe_file(self, path: str, language: str | None) -> str:
        inputs = self.processor.apply_transcription_request(
            path, language=language, transcript_mode=self.mode
        ).to(self.model.device, dtype=self.model.dtype)
        out = self.model.generate(**inputs)
        text: str = self.processor.decode(
            out, skip_special_tokens=True, audio_chunk_index=inputs["audio_chunk_index"]
        )[0]
        return text
