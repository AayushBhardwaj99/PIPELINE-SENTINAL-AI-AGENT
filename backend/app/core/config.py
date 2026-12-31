from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
        str_strip_whitespace=True,
    )

    app_name: str = Field(default="Pipeline Sentinel", min_length=1)
    app_version: str = Field(default="0.1.0", min_length=1)
    app_env: Literal["development", "test", "production"] = "development"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[AnyHttpUrl] = [AnyHttpUrl("http://localhost:5173")]

    database_url: SecretStr = Field(
        default=SecretStr("postgresql+psycopg://localhost:5432/sentinel_db"),
        exclude=True,
    )
    database_host_override: str | None = None
    llm_provider: Literal["gemini"] = "gemini"
    gemini_api_key: SecretStr = Field(default=SecretStr(""), exclude=True)
    gemini_model: str = ""
    gemini_timeout_seconds: int = Field(default=30, ge=1, le=120)

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, origins: list[AnyHttpUrl]) -> list[AnyHttpUrl]:
        for origin in origins:
            if (
                origin.username
                or origin.password
                or origin.query
                or origin.fragment
                or origin.path != "/"
                or "*" in (origin.host or "")
            ):
                raise ValueError("Provide explicit HTTP origins without credentials or paths")
        return origins

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError("Invalid database URL") from None
        if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
            raise ValueError("A PostgreSQL URL using psycopg with host and database is required")
        return value

    @property
    def db_url(self) -> URL:
        url = make_url(self.database_url.get_secret_value())
        if self.database_host_override:
            return url.set(host=self.database_host_override, port=5432)
        return url

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key.get_secret_value().strip() and self.gemini_model)


@lru_cache
def get_settings() -> Settings:
    return Settings()
