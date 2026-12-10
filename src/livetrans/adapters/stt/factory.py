"""Build the speech recognizer a catalog entry names."""

from __future__ import annotations

from typing import Any

from livetrans.config.catalog import Candidate
from livetrans.errors import UnsupportedError

ALIGNER = "qwen3-aligner-0.6b"  # word timestamps for the Qwen3-ASR recognizers


def load(c: Candidate, repo_or_path: str, device: str | None = None, allow_download: bool = False) -> Any:
    """Return an object implementing the STT ports its backend supports."""
    if c.backend == "mlx-whisper":
        from livetrans.adapters.stt.whisper import MlxWhisper

        return MlxWhisper(repo_or_path)
    if c.backend == "faster-whisper":
        from livetrans.adapters.stt.whisper import FasterWhisper

        return FasterWhisper(repo_or_path)
    if c.backend == "cohere":
        from livetrans.adapters.stt.cohere import CohereTranscriber

        return CohereTranscriber(repo_or_path, device=device)
    if c.backend == "qwen-asr":
        from livetrans.adapters.stt.qwen import QwenAsr
        from livetrans.config.catalog import CANDIDATES, resolve

        return QwenAsr(repo_or_path, resolve(CANDIDATES[ALIGNER], allow_download), device=device)
    if c.backend == "crispasr":
        raise UnsupportedError(
            f"{c.name}: the GGUF runtime (CrispASR) is not wired yet; "
            "benchmark 'cohere-nano' (same weights via transformers) instead."
        )
    raise UnsupportedError(f"{c.name}: backend {c.backend} is not a speech recognizer")
