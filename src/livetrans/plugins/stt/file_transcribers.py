"""Speech recognizers with a simple file-in/text-out call, used by the benchmark.

The live pipeline wraps these behind VAD segmentation (core.interfaces.SpeechRecognizer).
Heavy libraries are imported lazily so only the installed backend is needed.
"""

from __future__ import annotations

from typing import Protocol

from ...models import Candidate


class FileTranscriber(Protocol):
    def transcribe_file(self, path: str, language: str | None) -> str: ...


TimedText = tuple[float, float, str]


class TimedTranscriber(Protocol):
    """Batch mode: whole file -> timed segments + detected language."""

    def transcribe_segments(self, path: str, language: str | None) -> tuple[list[TimedText], str | None]: ...


class CohereTranscriber:
    """CohereLabs/cohere-transcribe-2.0-nano via transformers (usage from its model card)."""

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
        return self.processor.decode(out, skip_special_tokens=True,
                                     audio_chunk_index=inputs["audio_chunk_index"])[0]


class MlxWhisperTranscriber:
    def __init__(self, repo: str) -> None:
        import mlx_whisper

        self._mlx, self.repo = mlx_whisper, repo

    def transcribe_file(self, path: str, language: str | None) -> str:
        return self._mlx.transcribe(path, path_or_hf_repo=self.repo, language=language)["text"].strip()

    def transcribe_segments(self, path: str, language: str | None) -> tuple[list[TimedText], str | None]:
        r = self._mlx.transcribe(path, path_or_hf_repo=self.repo, language=language,
                                 condition_on_previous_text=False)  # limits runaway repetition on films
        segs = [(float(s["start"]), float(s["end"]), s["text"].strip()) for s in r.get("segments", [])
                if s.get("text", "").strip() and s.get("no_speech_prob", 0) < 0.6]
        return segs, r.get("language")


class FasterWhisperTranscriber:
    def __init__(self, repo: str) -> None:
        from faster_whisper import WhisperModel

        self.model = WhisperModel(repo, device="cpu", compute_type="int8")

    def transcribe_file(self, path: str, language: str | None) -> str:
        segments, _ = self.model.transcribe(path, language=language, vad_filter=True)
        return "".join(s.text for s in segments).strip()

    def transcribe_segments(self, path: str, language: str | None) -> tuple[list[TimedText], str | None]:
        segments, info = self.model.transcribe(path, language=language, vad_filter=True,
                                               condition_on_previous_text=False)
        segs = [(float(s.start), float(s.end), s.text.strip()) for s in segments
                if s.text.strip() and s.no_speech_prob < 0.6]
        return segs, info.language


def load(c: Candidate, repo_or_path: str) -> FileTranscriber:
    if c.backend == "crispasr":
        raise NotImplementedError(f"{c.name}: the GGUF runtime (CrispASR) is not wired yet; "
                                  "benchmark 'cohere-nano' (same weights via transformers) instead.")
    cls = {"cohere": CohereTranscriber, "mlx-whisper": MlxWhisperTranscriber,
           "faster-whisper": FasterWhisperTranscriber}[c.backend]
    return cls(repo_or_path)
