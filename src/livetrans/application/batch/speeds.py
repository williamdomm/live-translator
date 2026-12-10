"""Speeds measured on this machine, so the next plan's time estimate matches it.

Profiles carry rough defaults; after each run the measured speed of each step is blended into a small JSON
file next to the models (half old, half new, so one unusual film does not swing the estimate).
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

from livetrans.config.profiles import Profile
from livetrans.config.settings import get_settings

KEYS = ("stt_rtf", "mt_s_per_line", "tts_s_per_line")


def _file() -> Path:
    return get_settings().models_dir.parent / "speeds.json"


def _all() -> dict[str, dict[str, float]]:
    with contextlib.suppress(OSError, ValueError):
        data = json.loads(_file().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _key(profile: Profile) -> str:
    return f"{profile.name}/{profile.mt}"  # the translation model sets most of the speed


def load(profile: Profile) -> dict[str, float]:
    defaults = {
        "stt_rtf": profile.est_stt_rtf,
        "mt_s_per_line": profile.est_mt_s_per_line,
        "tts_s_per_line": 2.5 * profile.est_tts_rtf,
    }
    return {**defaults, **_all().get(_key(profile), {})}


def record(profile: Profile, key: str, value: float) -> None:
    if key not in KEYS or not value > 0:
        return
    data = _all()
    mine = data.setdefault(_key(profile), {})
    mine[key] = round(value if key not in mine else (mine[key] + value) / 2, 4)
    with contextlib.suppress(OSError):
        _file().parent.mkdir(parents=True, exist_ok=True)
        _file().write_text(json.dumps(data, indent=2), encoding="utf-8")
