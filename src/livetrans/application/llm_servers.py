"""Start the llama-server processes a profile needs (same on macOS and Windows)."""

from __future__ import annotations

import logging
from pathlib import Path

from livetrans.adapters.llm.server import LlamaServer
from livetrans.config.catalog import CANDIDATES, resolve
from livetrans.config.profiles import Profile, live_model
from livetrans.errors import ModelNotAvailableError

log = logging.getLogger(__name__)


def _optional(name: str | None, allow_download: bool) -> str | None:
    if not name:
        return None
    try:
        return resolve(CANDIDATES[name], allow_download)
    except ModelNotAvailableError as exc:
        log.info("optional model %s not on disk (%s); continuing without it", name, exc)
        return None


def translation_server(
    profile: Profile,
    allow_download: bool,
    log_dir: Path,
    *,
    live: bool = False,
    slots: int = 1,
    cpu_threads: int | None = None,
) -> LlamaServer:
    """The translation model (`live_mt` in live mode), with speculative decoding when the profile names
    a different, smaller draft model of the same family."""
    main = CANDIDATES[live_model(profile) if live else profile.mt]
    log_dir.mkdir(parents=True, exist_ok=True)
    draft = _optional(profile.spec_draft_mt, allow_download) if profile.spec_draft_mt != main.name else None
    too_big = profile.gpu_memory_mb is not None and main.size_mb > 0.75 * profile.gpu_memory_mb
    return LlamaServer(
        resolve(main, allow_download),
        n_gpu_layers=None if too_big else 99,  # None: llama.cpp puts as many layers on the GPU as fit
        ctx=profile.llm_ctx,
        kv_cache_type=profile.kv_cache_type,
        log_path=log_dir / f"llama-{main.name}.log",
        draft_model_path=draft,
        speculation=None if draft else profile.mt_speculation,
        slots=slots,
        cpu_threads=None if too_big else cpu_threads,  # a split model needs the processor itself
    )


def draft_server(profile: Profile, allow_download: bool, log_dir: Path) -> LlamaServer | None:
    """A separate small model for live draft translations of half-finished sentences, so drafts never
    queue behind final translations. None when the profile has no distinct draft model (Windows 940MX:
    drafts then go to the main 1.8B server)."""
    if profile.live_partials_s is None or profile.live_draft_mt in (None, live_model(profile)):
        return None  # no distinct draft model: drafts use the live translation server itself
    path = _optional(profile.live_draft_mt, allow_download)
    if path is None:
        return None
    log_dir.mkdir(parents=True, exist_ok=True)
    return LlamaServer(
        path,
        ctx=min(2048, profile.llm_ctx),  # drafts carry no context
        kv_cache_type=profile.kv_cache_type,
        log_path=log_dir / f"llama-draft-{profile.live_draft_mt}.log",
    )
