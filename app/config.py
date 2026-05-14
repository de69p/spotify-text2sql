"""Application configuration via pydantic-settings (reads .env automatically)."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration values.  Precedence: env vars > .env file > defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    openai_api_key: str = ""
    """OpenAI API key.  Must be set via OPENAI_API_KEY env var."""

    database_path: str = "data/spotify.db"
    """Path to the SQLite database file."""

    model_name: str = "gpt-4o-mini"
    """OpenAI chat model to use for SQL generation."""

    max_retries: int = 3
    """Maximum number of self-correction retries when SQL execution fails."""

    log_level: str = "INFO"
    """Python logging level (DEBUG, INFO, WARNING, ERROR)."""
