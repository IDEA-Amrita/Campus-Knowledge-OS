from functools import lru_cache
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    env_path: ClassVar[Path] = Path(__file__).resolve().parents[3] / ".env"
    model_config = SettingsConfigDict(env_file=env_path, extra="ignore")

    app_name: str = "Campus Knowledge OS API"
    api_prefix: str = "/api/v1"
    postgres_url: str = "postgresql+asyncpg://campusos_app:campusos-local-app-only@localhost:5432/campusos"
    migration_database_url: str = ""
    redis_url: str = "redis://localhost:6379/0"
    storage_dir: str = "./data/documents"
    document_storage_backend: Literal["local", "supabase"] = "local"
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_storage_bucket: str = "campus-documents"
    max_upload_bytes: int = Field(default=50 * 1024 * 1024, ge=1, le=500 * 1024 * 1024)
    jwt_secret_key: str = ""
    jwt_access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    llm_model: str = "gpt-4o-mini"
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        if len(value) < 32 or value == "replace-with-a-different-long-random-secret":
            raise ValueError("JWT_SECRET_KEY must be a unique random value of at least 32 characters")
        return value

    @field_validator("embedding_dimensions")
    @classmethod
    def validate_embedding_dimensions(cls, value: int) -> int:
        if value != 1536:
            raise ValueError("The current PostgreSQL vector columns require EMBEDDING_DIMENSIONS=1536")
        return value

    @model_validator(mode="after")
    def validate_origins(self):
        if "*" in self.cors_origins:
            raise ValueError("ALLOWED_ORIGINS cannot contain '*' while credentialed CORS is enabled")
        return self

    @model_validator(mode="after")
    def validate_document_storage(self):
        if self.document_storage_backend == "supabase":
            if not self.supabase_url.startswith("https://"):
                raise ValueError("SUPABASE_URL must be an https URL when DOCUMENT_STORAGE_BACKEND=supabase")
            if not self.supabase_service_role_key:
                raise ValueError("SUPABASE_SERVICE_ROLE_KEY is required for Supabase document storage")
            if not self.supabase_storage_bucket.strip():
                raise ValueError("SUPABASE_STORAGE_BUCKET cannot be empty")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
