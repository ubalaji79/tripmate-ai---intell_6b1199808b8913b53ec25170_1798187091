"""Application configuration loaded from environment variables / .env file."""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized, validated settings for TripMate AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "TripMate AI"
    app_env: str = "development"
    app_version: str = "1.0.0"
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"
    default_currency: str = "INR"
    request_timeout_seconds: float = Field(default=20.0, gt=0.0, le=120.0)
    demo_mode_on_missing_keys: bool = True

    # Groq LLM
    groq_api_key: Optional[str] = None
    groq_model: str = "llama-3.1-8b-instant"
    groq_temperature: float = Field(default=0.3, ge=0.0, le=1.5)

    # AviationStack
    aviationstack_api_key: Optional[str] = None
    aviationstack_base_url: str = "https://api.aviationstack.com/v1"

    # Tavily
    tavily_api_key: Optional[str] = None
    tavily_base_url: str = "https://api.tavily.com"

    # PostgreSQL Checkpointing
    database_url: Optional[str] = None
    use_postgres_checkpointer: bool = True

    # CORS
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:8000", "http://127.0.0.1:8000"]
    )

    @field_validator("groq_api_key", "aviationstack_api_key", "tavily_api_key", "database_url", mode="before")
    @classmethod
    def empty_str_to_none(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @field_validator("default_currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        cleaned = (value or "INR").strip().upper()
        return cleaned if len(cleaned) == 3 and cleaned.isalpha() else "INR"

    @field_validator("aviationstack_base_url", "tavily_base_url", mode="before")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/") if isinstance(value, str) else value

    @property
    def has_groq(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def has_aviationstack(self) -> bool:
        return bool(self.aviationstack_api_key)

    @property
    def has_tavily(self) -> bool:
        return bool(self.tavily_api_key)

    @property
    def has_database(self) -> bool:
        return bool(self.database_url)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
