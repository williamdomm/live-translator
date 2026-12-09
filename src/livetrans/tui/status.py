"""Facts the UI shows next to its controls: free disk, which models are on disk, downloading one."""

from __future__ import annotations

import shutil
from pathlib import Path

from livetrans.config.catalog import Candidate, repo_folder, resolve
from livetrans.config.profiles import Profile
from livetrans.config.settings import get_settings


def free_gb(path: Path | None = None) -> float:
    p = path or get_settings().models_dir
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free / 1e9


def cached_repos() -> set[str]:
    from huggingface_hub import scan_cache_dir

    try:
        return {repo.repo_id for repo in scan_cache_dir().repos}
    except Exception:  # no cache folder yet
        return set()


def is_downloaded(c: Candidate, cached: set[str]) -> bool:
    if c.file:
        return (get_settings().models_dir / c.file).exists()
    return c.repo in cached or (repo_folder(c) / "config.json").exists()


def profile_models(profile: Profile) -> set[str]:
    names = {profile.stt, profile.batch_stt, profile.mt, *profile.tts.values()}
    names |= {n for n in (profile.live_mt, profile.live_draft_mt, profile.spec_draft_mt) if n}
    if profile.memory_llm:
        names.add(profile.memory_llm)
    return names


def download(c: Candidate, profile: Profile) -> str:
    """Fetch one model the way the app later loads it; returns where it went."""
    if c.file:
        return resolve(c, allow_download=True)
    if c.backend == "vieneu":  # the SDK picks its own files (int8/fp32 ONNX) on first load
        from livetrans.adapters.tts.vieneu import VieneuSynth

        VieneuSynth(precision=profile.tts_precision)
        return c.repo
    from huggingface_hub import snapshot_download

    return str(snapshot_download(c.repo))
