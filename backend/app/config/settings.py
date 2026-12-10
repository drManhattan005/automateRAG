from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    MAX_UPLOAD_MB: int = 10
    MAX_PAGES: int = 50
    SESSION_TTL_SECONDS: int = 3600
    TOKEN_COUNTER: str = "tiktoken"
    SESSION_DIR: str | None = None


def get_settings() -> Settings:
    """Return a fresh Settings instance reading current environment variables."""
    return Settings()
