"""Settings read from the environment (or a local ``.env`` file), checked at startup."""

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed configuration. Field ``x`` is read from the variable ``HERON_X``."""

    model_config = SettingsConfigDict(
        env_prefix="HERON_", env_file=".env", extra="ignore", env_parse_none_str="none"
    )

    db: str | None = None  # SQLite file for the verdicts; None = do not store them
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    model: str = "gemini-3.5-flash-lite"  # a pinned, stable model id (as of Oct 2026)
    # Gemini 3 thinking effort; "none" = the model's default (Gemini 2.5 rejects the field)
    thinking_level: Literal["minimal", "low", "medium", "high"] | None = "low"
    # a secret, with its own name: SecretStr hides the value in repr() and in logs
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
