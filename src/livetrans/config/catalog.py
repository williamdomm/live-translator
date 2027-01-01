"""Catalog of candidate models per pipeline stage, and where their weights come from.

Weights are never downloaded implicitly: `resolve()` only fetches when the caller passes
allow_download=True (the CLI's --download flag).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from livetrans.config.settings import get_settings
from livetrans.errors import ModelNotAvailableError

Stage = Literal["mt", "stt", "aligner", "tts", "isolator"]
Backend = Literal[
    "llama-server", "cohere", "qwen-asr", "crispasr", "mlx-whisper", "faster-whisper", "vieneu", "inworld"
]
Prompt = Literal["", "hymt", "hymt-lite", "chat"]


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    stage: Stage
    backend: Backend
    repo: str
    file: str | None = None  # single file to fetch (GGUF); None = library downloads the repo itself
    size_mb: int = 0
    license: str = ""
    platforms: tuple[str, ...] = ("darwin", "win32", "linux")
    prompt: Prompt = ""  # MT only
    note: str = ""


_ALL = [
    # ---- translation -------------------------------------------------------------------
    Candidate(
        name="hymt3-1.8b-q4",
        stage="mt",
        backend="llama-server",
        repo="tencent/Hy-MT3-1.8B-GGUF",
        file="Hy-MT3-1.8B-Q4_K_M.gguf",
        size_mb=1350,
        license="Apache-2.0",
        prompt="hymt-lite",
        note="940MX (fits 2 GB VRAM) / M1 8 GB; weak on multi-constraint prompts",
    ),
    Candidate(
        name="hymt3-7b-q4",
        stage="mt",
        backend="llama-server",
        repo="tencent/Hy-MT3-7B-GGUF",
        file="Hy-MT3-7B-Q4_K_M.gguf",
        size_mb=5146,
        license="Apache-2.0",
        prompt="hymt",
        note="M1 16 GB",
    ),
    Candidate(
        name="qwen3-4b-q4",
        stage="mt",
        backend="llama-server",
        repo="Qwen/Qwen3-4B-GGUF",
        file="Qwen3-4B-Q4_K_M.gguf",
        size_mb=2497,
        license="Apache-2.0",
        prompt="chat",
        note="MT baseline; memory LLM (glossary, scene summary) on the Mac",
    ),
    # ---- speech recognition ------------------------------------------------------------
    Candidate(
        name="whisper-turbo-mlx",
        stage="stt",
        backend="mlx-whisper",
        repo="mlx-community/whisper-large-v3-turbo",
        size_mb=1614,
        license="MIT",
        platforms=("darwin",),
        note="Mac live + batch",
    ),
    Candidate(
        name="whisper-small-mlx",
        stage="stt",
        backend="mlx-whisper",
        repo="mlx-community/whisper-small-mlx",
        size_mb=481,
        license="MIT",
        platforms=("darwin",),
        note="candidate for faster live STT on the Mac",
    ),
    Candidate(
        name="whisper-turbo-ct2",
        stage="stt",
        backend="faster-whisper",
        repo="deepdml/faster-whisper-large-v3-turbo-ct2",
        size_mb=1620,
        license="MIT",
        note="Windows batch (CPU int8)",
    ),
    Candidate(
        name="whisper-small-ct2",
        stage="stt",
        backend="faster-whisper",
        repo="Systran/faster-whisper-small",
        size_mb=486,
        license="MIT",
        note="Windows live (CPU); baseline",
    ),
    Candidate(
        name="cohere-nano",
        stage="stt",
        backend="cohere",
        repo="CohereLabs/cohere-transcribe-2.0-nano",
        size_mb=915,
        license="Apache-2.0",
        note="live STT (macOS GPU / Windows CPU): no 30 s window, vi/en/ja/zh",
    ),
    Candidate(
        name="qwen3-asr-0.6b",
        stage="stt",
        backend="qwen-asr",
        repo="Qwen/Qwen3-ASR-0.6B-hf",
        size_mb=1492,
        license="Apache-2.0",
        note="batch STT candidate: far stronger than Whisper on Chinese and on noisy audio (Qwen's tables)",
    ),
    Candidate(
        name="qwen3-aligner-0.6b",
        stage="aligner",
        backend="qwen-asr",
        repo="Qwen/Qwen3-ForcedAligner-0.6B-hf",
        size_mb=1750,
        license="Apache-2.0",
        note="word timestamps for Qwen3-ASR (zh/en/ja; not vi)",
    ),
    Candidate(
        name="cohere-nano-gguf",
        stage="stt",
        backend="crispasr",
        repo="cstr/cohere-transcribe-2.0-nano-GGUF",
        file="cohere-transcribe-2-nano-q4_k.gguf",
        size_mb=284,
        license="Apache-2.0",
        note="runtime (CrispASR) not wired yet",
    ),
    # ---- voice-over --------------------------------------------------------------------
    Candidate(
        name="vieneu-v3-turbo",
        stage="tts",
        backend="vieneu",
        repo="pnnbao-ump/VieNeu-TTS-v3-Turbo",
        size_mb=600,
        license="Apache-2.0",
        note="Vietnamese; ONNX on CPU",
    ),
    # ---- voice isolation (experimental, not in any profile) ----------------------------
    Candidate(
        name="inworld-isolator",
        stage="isolator",
        backend="inworld",
        repo="inworld/voice-isolator",
        size_mb=489,
        license="Apache-2.0",
        note="~6x slower than real time on CPU, keeps reverb",
    ),
]
CANDIDATES: dict[str, Candidate] = {c.name: c for c in _ALL}


def repo_folder(c: Candidate) -> Path:
    """`<models dir>/<owner>--<name>`: where a whole repo may be placed instead of the HF cache."""
    return get_settings().models_dir / c.repo.replace("/", "--")


def cached_repos() -> set[str]:
    from huggingface_hub import scan_cache_dir

    try:
        return {repo.repo_id for repo in scan_cache_dir().repos}
    except Exception:  # no cache folder yet
        return set()


def _is_complete(c: Candidate) -> bool:
    """False for a repo whose download was interrupted: its folder is in the cache, some files are not."""
    if c.backend == "vieneu":  # its library fetches only the files it uses, never the whole repo
        return True
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import IncompleteSnapshotError, LocalEntryNotFoundError

    try:
        snapshot_download(c.repo, local_files_only=True)
    except (IncompleteSnapshotError, LocalEntryNotFoundError):
        return False
    return True


def is_on_disk(c: Candidate, cached: set[str] | None = None) -> bool:
    if c.file:
        return (get_settings().models_dir / c.file).exists()
    if (repo_folder(c) / "config.json").exists():
        return True
    return c.repo in (cached_repos() if cached is None else cached) and _is_complete(c)


def resolve(c: Candidate, allow_download: bool) -> str:
    """Return a local path (single files, or a whole repo placed in the models folder) or a repo id
    (library-managed models, fetched into the Hugging Face cache)."""
    # Xet transfers stalled repeatedly on a slow connection; plain HTTP resumes reliably.
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    models_dir = get_settings().models_dir
    if c.file is None:
        folder = repo_folder(c)
        if (folder / "config.json").exists():  # e.g. fetched with a resumable downloader
            return str(folder)
        if not allow_download:
            os.environ["HF_HUB_OFFLINE"] = "1"  # make HF-based libraries fail instead of fetching
        return c.repo
    local = models_dir / c.file
    if local.exists():
        return str(local)
    if not allow_download:
        raise ModelNotAvailableError(
            f"Missing {c.file} ({c.size_mb} MB) from huggingface.co/{c.repo}. Re-run with --download."
        )
    from huggingface_hub import hf_hub_download

    models_dir.mkdir(parents=True, exist_ok=True)
    return hf_hub_download(c.repo, c.file, local_dir=models_dir)
