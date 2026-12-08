"""Registry of candidate models per pipeline stage, and where their weights come from.

Weights are never downloaded implicitly: `resolve()` only fetches when the caller
passes allow_download=True (the CLI's `--download` flag).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

MODELS_DIR = Path(os.environ.get("LIVETRANS_MODELS", Path(__file__).resolve().parents[2] / "models"))


@dataclass(frozen=True)
class Candidate:
    name: str
    stage: str      # mt | stt | tts | isolator
    backend: str    # llama-server | cohere | crispasr | mlx-whisper | faster-whisper | vieneu | inworld
    repo: str
    file: str | None = None  # single file to fetch (GGUF); None = library downloads the repo itself
    size_mb: int = 0
    license: str = ""
    platforms: tuple[str, ...] = ("darwin", "win32", "linux")
    prompt: str = ""  # MT only: hymt | hymt-lite | chat
    note: str = ""


CANDIDATES: dict[str, Candidate] = {c.name: c for c in [
    # ---- translation ---------------------------------------------------------------
    Candidate("hymt3-1.8b-q4", "mt", "llama-server", "tencent/Hy-MT3-1.8B-GGUF",
              "Hy-MT3-1.8B-Q4_K_M.gguf", 1350, "Apache-2.0", prompt="hymt-lite",
              note="940MX (fits 2 GB VRAM) / M1 8 GB; weak on multi-constraint prompts"),
    Candidate("hymt3-7b-q4", "mt", "llama-server", "tencent/Hy-MT3-7B-GGUF",
              "Hy-MT3-7B-Q4_K_M.gguf", 5146, "Apache-2.0", prompt="hymt", note="M1 16 GB"),
    Candidate("qwen3-4b-q4", "mt", "llama-server", "Qwen/Qwen3-4B-GGUF",
              "Qwen3-4B-Q4_K_M.gguf", 2497, "Apache-2.0", prompt="chat", note="baseline"),
    # ---- speech recognition --------------------------------------------------------
    Candidate("cohere-nano", "stt", "cohere", "CohereLabs/cohere-transcribe-2.0-nano",
              size_mb=915, license="Apache-2.0", note="transformers; vi/en/ja/zh in one model"),
    Candidate("cohere-nano-gguf", "stt", "crispasr", "cstr/cohere-transcribe-2.0-nano-GGUF",
              "cohere-transcribe-2-nano-q4_k.gguf", 284, "Apache-2.0",
              note="940MX CPU; runtime (CrispASR) not wired yet"),
    Candidate("whisper-turbo-mlx", "stt", "mlx-whisper", "mlx-community/whisper-large-v3-turbo",
              size_mb=1614, license="MIT", platforms=("darwin",), note="baseline (Mac)"),
    Candidate("whisper-turbo-ct2", "stt", "faster-whisper", "deepdml/faster-whisper-large-v3-turbo-ct2",
              size_mb=1620, license="MIT", note="Windows batch mode (CPU int8); slower than real time is fine offline"),
    Candidate("whisper-small-ct2", "stt", "faster-whisper", "Systran/faster-whisper-small",
              size_mb=486, license="MIT", note="baseline (Windows CPU)"),
    # ---- voice-over ----------------------------------------------------------------
    Candidate("vieneu-v3-turbo", "tts", "vieneu", "pnnbao-ump/VieNeu-TTS-v3-Turbo",
              size_mb=600, license="Apache-2.0", note="Vietnamese; ONNX on CPU"),
    # ---- voice isolation (before STT) ----------------------------------------------
    Candidate("inworld-isolator", "isolator", "inworld", "inworld/voice-isolator",
              size_mb=489, license="Apache-2.0",
              note="not in any profile: ~6x slower than real time on CPU, keeps reverb"),
]}


def resolve(c: Candidate, allow_download: bool) -> str:
    """Return a local path (single-file models) or a repo id (library-managed models)."""
    if c.file is None:
        if not allow_download:
            # Make HF-based libraries fail instead of silently fetching weights.
            os.environ["HF_HUB_OFFLINE"] = "1"
        return c.repo
    local = MODELS_DIR / c.file
    if local.exists():
        return str(local)
    if not allow_download:
        raise SystemExit(
            f"Missing {c.file} ({c.size_mb} MB) from huggingface.co/{c.repo}. "
            "Re-run with --download to fetch it."
        )
    from huggingface_hub import hf_hub_download

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    return hf_hub_download(c.repo, c.file, local_dir=MODELS_DIR)
