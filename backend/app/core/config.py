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
    # "auto" picks Gemini when its key is set, then the OpenAI-compatible
    # provider, then none (lexical search and structured facts still work).
    ai_provider: Literal["auto", "gemini", "openai", "none"] = "auto"
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_embedding_model: str = "gemini-embedding-2"
    gemini_llm_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    llm_model: str = "gpt-4o-mini"
    visitor_questions_per_minute: int = 20
    # Passages embedded in the background each minute. Lower it if questions compete for the same quota; 0 turns it off.
    embeddings_per_minute: int = Field(default=50, ge=0, le=1000)
    # The free Gemini tier allows 1,000 a day, shared with questions. 0 means no daily limit.
    embeddings_per_day: int = Field(default=800, ge=0)
    login_max_failures: int = Field(default=8, ge=1, le=1000)
    login_failure_window_minutes: int = Field(default=15, ge=1, le=1440)
    ocr_enabled: bool = True
    ocr_language: str = "eng"
    ocr_max_pages: int = Field(default=60, ge=1, le=2000)
    max_document_pages: int = Field(default=1500, ge=1, le=10000)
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
    def active_ai_provider(self) -> str:
        """Provider that has credentials, or "none"."""
        available = {"gemini": bool(self.gemini_api_key), "openai": bool(self.openai_api_key)}
        if self.ai_provider == "auto":
            return next((name for name, ready in available.items() if ready), "none")
        return self.ai_provider if available.get(self.ai_provider) else "none"

    @property
    def active_embedding_model(self) -> str:
        """Identifier stored with every vector; only equal identifiers are compared."""
        return self.gemini_embedding_model if self.active_ai_provider == "gemini" else self.embedding_model

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
