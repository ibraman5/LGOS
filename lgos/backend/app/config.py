"""Application settings. Every secret and deployment-specific value comes from the environment (.env)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="LGOS_", extra="ignore")

    env: Literal["development", "production", "test"] = "development"
    database_url: str = "postgresql+psycopg://lgos:lgos@localhost:5432/lgos"
    redis_url: str = ""  # optional; enables shared rate limiting across workers

    # Sessions / cookies
    cookie_secure: bool = True
    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    cors_origins: str = ""  # comma-separated; empty = same-origin only (recommended behind Nginx)

    # Login protection
    password_min_length: int = 12
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    login_rate_per_minute: int = 10

    # AI advisor – provider is swappable; keys never leave the backend
    llm_provider: Literal["none", "openai_compatible", "anthropic"] = "none"
    llm_base_url: str = "https://api.openai.com/v1"  # e.g. http://ollama:11434/v1 for a local model
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = 60.0
    llm_max_tool_rounds: int = 6
    advisor_rate_per_minute: int = 20

    # Embeddings for semantic search (OpenAI-compatible /embeddings). Empty model = built-in lexical hashing.
    embed_base_url: str = ""  # defaults to llm_base_url
    embed_api_key: str = ""   # defaults to llm_api_key
    embed_model: str = ""
    # Vision-capable model for photo analysis (defaults to llm_model; must accept image input)
    vision_model: str = ""

    # Files, citizen portal, payments
    upload_dir: str = "/data/uploads"
    max_upload_mb: int = 10
    secret_key: str = ""  # HMAC pepper for hashed identifiers (national id); set a long random value
    portal_enabled: bool = True
    payment_provider: Literal["simulated"] = "simulated"  # real gateways plug in via app/portal/payments.py
    citizen_session_hours: int = 2

    # Scheduler
    scheduler_interval_seconds: int = 60

    # Map
    map_tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    map_tile_attribution: str = "© OpenStreetMap contributors"

    log_level: str = "INFO"
    json_logs: bool = True

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Fields the frontend may read (never secrets).
PUBLIC_SETTINGS = ("map_tile_url", "map_tile_attribution", "llm_provider", "env", "payment_provider", "max_upload_mb")
SENSITIVE = Field(repr=False)
