"""Application configuration using pydantic-settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the ProjectDock control plane."""

    model_config = SettingsConfigDict(
        env_prefix="PROJECTDOCK_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "test", "production"] = "development"
    app_name: str = "ProjectDock"
    host: str = "127.0.0.1"
    port: int = 8742

    database_url: str = "sqlite:///./projectdock.db"
    secret_key: str = Field(
        default="dev-only-change-before-production-use-64-chars-minimum-please",
        min_length=32,
    )
    encryption_key: str = ""
    access_token_expire_minutes: int = 1440
    # CORS allowed origins (comma-separated)
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    rate_limit_requests_per_minute: int = 120

    # GitHub integration (optional; required for private repos & webhook verification)
    github_token: str = ""
    github_webhook_secret: str = ""

    # Autonomous health-check scheduler
    health_scheduler_enabled: bool = True
    health_scheduler_poll_seconds: int = 15

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
