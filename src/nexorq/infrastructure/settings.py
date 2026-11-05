from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEXORQ_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_url: SecretStr = Field(repr=False)
    bot_token: SecretStr | None = Field(default=None, repr=False)
    admin_ids: tuple[int, ...] = ()
    feed_interval: int = Field(default=600, ge=60, le=86400)
    worker_interval: int = Field(default=10, ge=1, le=60)
    deletion_journal: Path = Path(".superpowers/privacy/deletions.jsonl")

    @field_validator("admin_ids")
    @classmethod
    def validate_admin_ids(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(identifier <= 0 for identifier in value):
            raise ValueError("Administrator IDs must be positive Telegram user IDs")
        return tuple(dict.fromkeys(value))

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
            if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
                raise ValueError
            if url.port is not None and not 1 <= url.port <= 65535:
                raise ValueError
        except Exception:
            raise ValueError("Use a PostgreSQL URL with the postgresql+psycopg driver") from None
        return value

    @field_validator("bot_token", mode="before")
    @classmethod
    def validate_bot_token(cls, value):
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if raw in (None, ""):
            return None
        from aiogram.utils.token import TokenValidationError, validate_token

        try:
            validate_token(raw)
        except (TokenValidationError, TypeError):
            raise ValueError("Invalid Telegram bot token") from None
        return SecretStr(raw)

    def get_database_url(self) -> URL:
        return make_url(self.database_url.get_secret_value())
