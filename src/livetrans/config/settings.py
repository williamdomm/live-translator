"""Application settings.

Precedence: environment variables (LIVETRANS_*) > a .env file > the user's saved preferences
(`settings.json` in the OS config folder, written by the UI and `livetrans config`) > defaults.
"""

from __future__ import annotations

import contextlib
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import platformdirs
from pydantic import Field
from pydantic_settings import (
    BaseSettings,
    InitSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from livetrans.config.files import write_text
from livetrans.domain.types import Style

log = logging.getLogger(__name__)
UiLanguage = Literal["en", "vi"]
SAVED_KEYS = ("ui_language", "style", "batch_out_dir")  # what the user can change from the app


def prefs_file() -> Path:
    return Path(platformdirs.user_config_dir("livetrans", appauthor=False)) / "settings.json"


def saved_preferences() -> dict[str, Any]:
    """The preferences file, or nothing when it is missing or damaged: the app must start either way. A
    damaged file is kept beside it as `settings.json.damaged`."""
    path = prefs_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        pass
    log.warning("cannot read %s; starting from the default preferences", path)
    with contextlib.suppress(OSError):
        path.replace(path.with_name(path.name + ".damaged"))
    return {}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LIVETRANS_", env_file=".env", extra="ignore")

    models_dir: Path = Field(
        default_factory=lambda: Path(platformdirs.user_data_dir("livetrans", appauthor=False)) / "models",
        description="Where single-file weights (GGUF) are stored; other models use the Hugging Face cache.",
    )
    profile: str | None = Field(default=None, description="Hardware profile; default chosen by OS.")
    llama_server: str = Field(default="llama-server", description="llama.cpp server executable.")
    log_level: str = "INFO"
    ui_language: UiLanguage = Field(default="en", description="Language of the app itself.")
    style: Style = Field(default=Style.NATURAL, description="Register of the translations.")
    batch_out_dir: Path | None = Field(
        default=None, description="Where batch results go; None = next to each video."
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        saved = InitSettingsSource(settings_cls, init_kwargs=saved_preferences())
        return init_settings, env_settings, dotenv_settings, saved, file_secret_settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def save_preferences(**changes: Any) -> Settings:
    """Persist user-changeable settings (see SAVED_KEYS) and return the reloaded settings.

    A value of None removes the saved preference, so the default applies again.
    """
    unknown = set(changes) - set(SAVED_KEYS)
    if unknown:
        raise ValueError(f"not a saved preference: {', '.join(sorted(unknown))}")
    Settings.model_validate({**get_settings().model_dump(), **changes})  # reject bad values first
    path = prefs_file()
    current = saved_preferences()
    for key, value in changes.items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = str(value)
    write_text(path, json.dumps(current, indent=2, ensure_ascii=False))
    get_settings.cache_clear()
    return get_settings()
