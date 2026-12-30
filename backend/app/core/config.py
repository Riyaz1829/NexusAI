"""Application settings, read from environment variables (prefix NEXUS_) and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NEXUS_",
        env_file=(str(REPO_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "test", "production"] = "development"
    secret_key: SecretStr = SecretStr("dev-insecure-secret-change-me-0123456789abcdef")
    api_key_pepper: SecretStr = SecretStr("dev-insecure-pepper-change-me-0123456789abcdef")
    access_token_minutes: int = 60
    jwt_algorithm: str = "HS256"

    database_url: str = "sqlite:///./var/nexus.sqlite3"
    data_dir: Path = Path("./var")
    max_upload_mb: int = 20
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:5173"])

    # LLM
    llm_provider: Literal["ollama", "anthropic", "rules"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    anthropic_model: str = "claude-haiku-5-5"
    # Non-streaming calls: keep max_tokens moderate (the client default is far larger and risks request timeouts).
    anthropic_max_tokens: int = 16000
    llm_timeout_seconds: float = 120.0

    # Embeddings / RAG
    embedding_provider: Literal["sentence-transformers", "hashing"] = "sentence-transformers"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    collection_version: str = "v1"
    chunk_size: int = 800
    chunk_overlap: int = 120
    rag_top_k: int = 5
    # Used only when no calibration file exists for the active configuration.
    rag_default_distance_threshold: float = 0.55

    # Agents
    agent_max_steps: int = 8
    agent_step_timeout_seconds: float = 120.0

    # API keys
    api_key_default_days: int = 90
    api_key_max_days: int = 365
    api_key_rotation_grace_hours: int = 24
    api_key_default_rate_per_minute: int = 60

    # Rate limits (per principal or IP)
    rate_login: str = "10/minute"
    rate_upload: str = "30/minute"
    rate_llm: str = "30/minute"
    rate_default: str = "300/minute"

    rate_password_reset: str = "5/minute"
    # At most this many reset emails per address in any 15 minutes (extra requests are silently ignored).
    password_reset_per_email: int = 3

    # Password reset email. "file" writes .eml files to <data_dir>/mail_outbox (development);
    # "smtp" sends through the server below; "disabled" turns self-service reset off.
    mail_backend: Literal["file", "smtp", "disabled"] = "file"
    mail_from: str = "NexusAI <no-reply@localhost>"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    public_app_url: str = "http://localhost:5173"  # base of the link in reset emails
    password_reset_minutes: int = 30

    # Retention (days)
    retention_audit_days: int = 90
    retention_payload_days: int = 30
    retention_ip_days: int = 30

    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    @field_validator("bootstrap_admin_email")
    @classmethod
    def _valid_admin_email(cls, v: str | None) -> str | None:
        # Fail at startup rather than create an admin who can never log in (login validates emails).
        if v:
            from email_validator import EmailNotValidError, validate_email
            try:
                return validate_email(v, check_deliverability=False).normalized
            except EmailNotValidError as exc:
                raise ValueError(f"NEXUS_BOOTSTRAP_ADMIN_EMAIL is not a valid email: {exc}") from None
        return v

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        # Hosted Postgres (Render, Heroku-style) hands out postgres:// or postgresql:// URLs; without a driver
        # suffix SQLAlchemy would look for psycopg2, which is not installed. psycopg 3 is.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            if v.strip().startswith("["):
                import json
                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def path(self, *parts: str) -> Path:
        p = self.data_dir.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def is_insecure_default(self) -> bool:
        return any("dev-insecure" in v.get_secret_value() for v in (self.secret_key, self.api_key_pepper))


@lru_cache
def get_settings() -> Settings:
    return Settings()
