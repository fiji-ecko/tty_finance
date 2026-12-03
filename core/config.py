from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg:///tty_finance"
    db_echo: bool = False
    secret_key: str = "dev-secret-change-me"

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        url = value.strip()
        if not url.startswith("postgresql"):
            raise ValueError(
                "DATABASE_URL must start with 'postgresql' "
                "(e.g. 'postgresql+asyncpg://...')",
            )
        return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
