"""Application configuration via pydantic-settings.

Credentials loading:
- Local dev:   individual env vars from .env
- Production:  single JSON env var APP_CREDENTIALS injected via Cloud Run --set-secrets
               {"openai_api_key": "sk-...", "langfuse_public_key": "pk-lf-...", "langfuse_secret_key": "sk-lf-..."}
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """All configuration values.

    Precedence: individual env vars > APP_CREDENTIALS JSON > .env > defaults.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ==========================================================================
    # Credentials
    # Production: injected as single JSON secret -> APP_CREDENTIALS env var.
    # Local dev:  individual vars in .env; app_credentials stays None.
    # ==========================================================================

    app_credentials: Optional[str] = Field(
        default=None,
        description="JSON string with all credentials (Secret Manager -> Cloud Run).",
    )

    openai_api_key: str = Field(default="", description="OpenAI API key.")
    langfuse_public_key: str = Field(default="", description="Langfuse public key (optional).")
    langfuse_secret_key: str = Field(default="", description="Langfuse secret key (optional).")

    @model_validator(mode="after")
    def _parse_app_credentials(self) -> "Settings":
        """Unpack APP_CREDENTIALS JSON into individual credential fields."""
        if not self.app_credentials:
            return self
        try:
            creds: dict = json.loads(self.app_credentials)
            if not self.openai_api_key:
                self.openai_api_key = creds.get("openai_api_key", "")
            if not self.langfuse_public_key:
                self.langfuse_public_key = creds.get("langfuse_public_key", "")
            if not self.langfuse_secret_key:
                self.langfuse_secret_key = creds.get("langfuse_secret_key", "")
        except json.JSONDecodeError:
            logger.error("Failed to parse APP_CREDENTIALS JSON — check Secret Manager value.")
        return self

    # ==========================================================================
    # LLM
    # ==========================================================================

    model_name: str = Field(default="gpt-4o-mini", description="OpenAI model identifier.")
    max_retries: int = Field(default=3, description="Max self-correction retries on SQL failure.")

    # ==========================================================================
    # Database
    # ==========================================================================

    database_path: str = Field(default="data/spotify.db", description="Path to the SQLite database.")

    # ==========================================================================
    # Observability
    # ==========================================================================

    langfuse_host: str = Field(default="https://cloud.langfuse.com", description="Langfuse host URL.")
    log_level: str = Field(default="INFO", description="Python log level (DEBUG / INFO / WARNING / ERROR).")

    # ==========================================================================
    # Server
    # ==========================================================================

    port: int = Field(default=8080, description="HTTP port (Cloud Run injects $PORT automatically).")
