"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the AI Repository Root Cause Analyzer."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "AI Repository Root Cause Analyzer"
    app_env: str = "development"
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"
    api_auth_token: str = ""
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Storage Backends
    storage_backend: Literal["mongodb", "memory"] = "memory"
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_database: str = "rcd_analyzer"

    qdrant_url: str = ":memory:"
    qdrant_api_key: str = ""
    qdrant_collection: str = "repository_code_chunks"

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    use_celery: bool = False

    # Workspace & Security
    workspace_root: str = "./data/workspaces"
    allow_local_repos: bool = True
    local_repo_allowed_roots: str = ""
    max_file_size_bytes: int = 524_288  # 512 KB
    max_repo_files: int = 5000
    max_log_size_bytes: int = 2_097_152  # 2 MB

    # xAI Grok API
    xai_api_key: str = ""
    xai_base_url: str = "https://api.x.ai/v1"
    grok_model: str = "grok-3-mini"
    grok_reasoning_effort: str = "high"
    grok_timeout: int = 120
    grok_max_retries: int = 3

    # Embeddings
    embedding_provider: Literal["deterministic", "openai_compatible"] = "deterministic"
    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimension: int = 384

    # GitHub Integration
    github_token: str = ""
    github_api_base_url: str = "https://api.github.com"
    github_sync_limit: int = 100

    # Investigation & Cost Limits
    max_investigation_iterations: int = Field(default=3, ge=1, le=10)
    max_agent_tool_calls: int = Field(default=12, ge=1, le=50)
    max_agent_tokens: int = Field(default=16000, ge=1000, le=200000)
    investigation_timeout_seconds: int = Field(default=180, ge=10, le=600)
    rate_limit_requests_per_minute: int = Field(default=60, ge=1, le=1000)

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def workspace_path(self) -> Path:
        path = Path(self.workspace_root).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def allowed_local_roots(self) -> list[Path]:
        if not self.local_repo_allowed_roots.strip():
            return []
        return [
            Path(p.strip()).resolve()
            for p in self.local_repo_allowed_roots.split(",")
            if p.strip()
        ]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
