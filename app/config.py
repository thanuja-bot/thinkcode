"""Application settings loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for ThinkCode API."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = Field(default="development")
    app_secret_key: str = Field(default="dev-only-secret-change-in-production-32bytes")
    session_cookie_name: str = Field(default="thinkcode_session")
    session_ttl_hours: int = Field(default=24, ge=1, le=720)
    data_retention_days: int = Field(default=90, ge=1, le=3650)

    database_url: str = Field(default="sqlite:///./thinkcode_dev.db")

    runner_url: str = Field(default="http://127.0.0.1:8001")
    runner_internal_token: str = Field(default="")

    llm_provider: str = Field(default="demo")
    demo_mode: bool = Field(default=True)
    llm_temperature: float = Field(default=0.2, ge=0.0, le=1.0)
    llm_model: str = Field(default="gemini-2.5-flash")
    gemini_api_key: str = Field(default="")
    openai_api_key: str = Field(default="")
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    anthropic_api_key: str = Field(default="")

    allowed_origins: str = Field(default="http://localhost:8000,http://127.0.0.1:8000")
    max_request_bytes: int = Field(default=65536, ge=1024, le=1048576)
    cookie_secure: bool = Field(default=False)

    @property
    def cors_origins(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    def validate_production_safety(self) -> None:
        """Fail fast in production if insecure placeholder secrets or cookies are configured."""
        if self.app_env.lower() != "production":
            return
        if "change-me" in self.app_secret_key or "dev-only" in self.app_secret_key:
            raise ValueError("APP_SECRET_KEY must be replaced before running in production")
        if len(self.app_secret_key) < 32:
            raise ValueError("APP_SECRET_KEY must be at least 32 characters in production")
        if not self.runner_internal_token or "change-me" in self.runner_internal_token:
            raise ValueError("RUNNER_INTERNAL_TOKEN must be set to a random secret in production")
        if not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be true in production")


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
