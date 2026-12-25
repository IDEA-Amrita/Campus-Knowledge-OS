from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Values come from the environment, then from .env in the repository root."""

    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"

    postgres_url: SecretStr
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret_key: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = 60
    jwt_refresh_token_expire_days: int = 7
    login_max_failures: int = 5
    login_failure_window_minutes: int = 15

    llm_provider: Literal["gemini", "openai_compat"] = "gemini"
    llm_model: str = "gemini-3.8-flash"
    gemini_api_key: SecretStr = SecretStr("")
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")

    embedding_provider: Literal["local_bge", "gemini", "ollama"] = "local_bge"
    embedding_model: str = "BAAI/bge-base-en-v1.5"
    embedding_dimensions: int = Field(default=768, ge=768, le=768)  # matches the vector columns

    allowed_origins: str = "http://localhost:3000"

    @field_validator("jwt_secret_key")
    @classmethod
    def secret_is_strong(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 32 or secret.startswith("change-me"):
            raise ValueError("JWT_SECRET_KEY must be a random value of at least 32 characters")
        return value

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key.get_secret_value())
        return bool(self.llm_base_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()
