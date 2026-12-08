"""Application settings from environment variables (LIVETRANS_*) or a .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import platformdirs
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LIVETRANS_", env_file=".env", extra="ignore")

    models_dir: Path = Field(
        default_factory=lambda: Path(platformdirs.user_data_dir("livetrans", appauthor=False)) / "models",
        description="Where single-file weights (GGUF) are stored; other models use the Hugging Face cache.",
    )
    profile: str | None = Field(default=None, description="Hardware profile; default chosen by OS.")
    llama_server: str = Field(default="llama-server", description="llama.cpp server executable.")
    log_level: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
