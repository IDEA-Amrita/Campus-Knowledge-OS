from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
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
    # Works out what a question asks for, so speed matters more than style.
    llm_fast_model: str = "gemini-3.5-flash-lite"
    # Each model has its own free allowance, so one more is one more chance.
    llm_backup_model: str = "gemini-4-hydrogen"
    gemini_api_key: SecretStr = SecretStr("")
    # Takes over when the free Gemini allowance is used up or the service is busy.
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    groq_backup_model: str = "qwen/qwen3.8-27b"
    groq_fast_model: str = "openai/gpt-oss-20b"
    # Stands in when the others have used up their day.
    mistral_api_key: SecretStr = SecretStr("")
    mistral_model: str = "mistral-medium-latest"
    # A model on the same computer or a campus server. It writes answers when all others are out.
    # Cloudflare runs the same model as Groq, with its own daily allowance.
    cloudflare_account_id: str = ""
    cloudflare_api_token: SecretStr = SecretStr("")
    cloudflare_model: str = "@cf/openai/gpt-oss-120b"
    llm_base_url: str = ""
    llm_local_model: str = ""
    llm_api_key: SecretStr = SecretStr("")

    embedding_provider: Literal["local_bge", "gemini", "ollama"] = "local_bge"
    embedding_model: str = "BAAI/bge-base-en-v1.5"
    embedding_dimensions: int = Field(default=768, ge=768, le=768)  # matches the vector columns
    embedding_threads: int = Field(default=4, ge=1, le=64)

    min_similarity_threshold: float = 0.45
    top_k_retrieval: int = Field(default=6, ge=1, le=20)
    questions_per_minute: int = 12

    storage_root: Path = Path("../data/storage")
    inbox_root: Path = Path("../data/inbox")  # Files dropped into its folders are added by the worker.
    max_upload_mb: int = 50
    extraction_processes: int = Field(default=2, ge=1, le=8)
    ocr_max_pages: int = 60

    # The public ordering site of the canteens. Leave it empty to turn their menus off.
    canteen_site: str = "https://canteen.amrita.ac.in"
    # Hours between two checks of the campus intranet for new and changed documents. 0 turns them off.
    intranet_sync_hours: int = Field(default=0, ge=0, le=168)
    # New question papers added in one check, and which ones: a pattern for their names, or empty for all of them.
    papers_per_check: int = Field(default=0, ge=0, le=200)
    papers_match: str = ""
    # A mailbox of its own that event mails are passed on to. Without address and app password it is off.
    events_mail_host: str = "imap.gmail.com"
    events_mail_user: str = ""
    events_mail_password: SecretStr = SecretStr("")
    events_mail_minutes: int = Field(default=5, ge=1, le=1440)
    # The name with which the mail server signs its check of the sender.
    events_mail_checked_by: str = "mx.google.com"
    allowed_origins: str = "http://localhost:3000"

    @field_validator("jwt_secret_key")
    @classmethod
    def secret_is_strong(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 32 or secret.startswith("change-me"):
            raise ValueError("JWT_SECRET_KEY must be a random value of at least 32 characters")
        return value

    @model_validator(mode="after")
    def production_is_safe(self) -> Self:
        if self.app_env == "production":
            if "campusos_dev_password" in self.postgres_url.get_secret_value():
                raise ValueError("Set your own POSTGRES_PASSWORD in production")
            if any(not origin.startswith("https://") for origin in self.cors_origins):
                raise ValueError("ALLOWED_ORIGINS must be https addresses in production")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def llm_configured(self) -> bool:
        keys = (
            self.gemini_api_key.get_secret_value(),
            self.groq_api_key.get_secret_value(),
            self.mistral_api_key.get_secret_value(),
            self.cloudflare_account_id and self.cloudflare_api_token.get_secret_value(),
            self.llm_base_url,
        )
        return any(keys)


@lru_cache
def get_settings() -> Settings:
    return Settings()
