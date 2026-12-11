"""Models for the user interfaces: which ones this machine needs, which are on disk, free space, download."""

from __future__ import annotations

import shutil
from pathlib import Path

from livetrans.config.catalog import CANDIDATES, Candidate, cached_repos, is_on_disk, resolve
from livetrans.config.profiles import Profile
from livetrans.config.settings import get_settings


def free_gb(path: Path | None = None) -> float:
    p = path or get_settings().models_dir
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free / 1e9


def is_downloaded(c: Candidate, cached: set[str]) -> bool:
    return is_on_disk(c, cached)


def profile_models(profile: Profile) -> set[str]:
    names = {profile.stt, profile.batch_stt, profile.mt, *profile.tts.values()}
    names |= {n for n in (profile.live_mt, profile.live_draft_mt, profile.spec_draft_mt) if n}
    if profile.memory_llm:
        names.add(profile.memory_llm)
    names |= set(profile.batch_stt_by_lang.values())
    if any(CANDIDATES[n].backend == "qwen-asr" for n in names):
        names.add("qwen3-aligner-0.6b")  # the recognizer's word timestamps come from it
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


def required(profile: Profile) -> set[str]:
    """Models the app cannot work without on this machine (the glossary helper is optional)."""
    return profile_models(profile) - {profile.memory_llm or ""}


def batch_needs(profile: Profile, *, audio: bool, speech: bool, translate: bool = True) -> set[str]:
    """Models a batch run cannot do without: recognizers when a video has no usable subtitles, the
    translation model, and the voice-over model. Optional helpers (glossary model) are left out."""
    names: set[str] = set()
    if audio:
        names |= {profile.batch_stt, *profile.batch_stt_by_lang.values()}
        if any(CANDIDATES[n].backend == "qwen-asr" for n in names):
            names.add("qwen3-aligner-0.6b")
    if translate:
        names.add(profile.mt)
    if speech:
        names.add(profile.tts["vi"])
    return names


def missing(names: set[str]) -> list[Candidate]:
    """The named models that are not on disk yet, largest first."""
    cached = cached_repos()
    return sorted(
        (CANDIDATES[n] for n in names if not is_on_disk(CANDIDATES[n], cached)), key=lambda c: -c.size_mb
    )
