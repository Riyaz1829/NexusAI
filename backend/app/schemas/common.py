"""Pydantic request/response models for the REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    viewer_of_id: int | None = None
    created_at: datetime


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=72)
    full_name: str = Field("", max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class ProfileIn(BaseModel):
    full_name: str = Field(max_length=200)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=10, max_length=72)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=72)
    new_password: str = Field(min_length=10, max_length=72)


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[str] = Field(min_length=1)
    expires_in_days: int | None = Field(None, ge=1)
    rate_limit_per_minute: int | None = Field(None, ge=1, le=600)


class ApiKeyOut(ORM):
    id: int
    name: str
    key_prefix: str
    scopes: list[str]
    rate_limit_per_minute: int
    expires_at: datetime
    revoked_at: datetime | None
    revoke_reason: str | None
    rotated_from_id: int | None
    last_used_at: datetime | None
    created_at: datetime
    owner_id: int


class ApiKeyCreated(BaseModel):
    key: str = Field(description="shown once; store it now")
    api_key: ApiKeyOut


class AdminUserIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=72)
    full_name: str = ""
    role: str = Field("analyst", pattern="^(admin|analyst|viewer)$")
    viewer_of_id: int | None = None


class AdminUserPatch(BaseModel):
    role: str | None = Field(None, pattern="^(admin|analyst|viewer)$")
    is_active: bool | None = None
    viewer_of_id: int | None = None


class DatasetOut(ORM):
    id: int
    name: str
    original_filename: str
    file_type: str
    size_bytes: int
    content_sha256: str
    row_count: int
    column_count: int
    version: int
    root_id: int | None
    parent_dataset_id: int | None
    created_at: datetime


class DocumentOut(ORM):
    id: int
    filename: str
    file_type: str
    mime_type: str
    size_bytes: int
    page_count: int | None
    status: str
    index_version: int
    embedding_model: str | None
    chunk_size: int | None
    chunk_overlap: int | None
    chunk_count: int
    error: str | None
    created_at: datetime
    updated_at: datetime


class ModelOut(ORM):
    id: int
    name: str
    version: int
    task_type: str
    algorithm: str
    framework: str
    status: str
    dataset_id: int | None
    dataset_version: int
    dataset_sha256: str
    target_column: str | None
    random_seed: int
    hyperparameters: dict[str, Any]
    dependency_versions: dict[str, str]
    code_version: str | None
    artifact_sha256: str | None
    artifact_size: int | None
    metrics_summary: dict[str, Any]
    training_group: str | None
    split_config: dict[str, Any]
    error: str | None
    created_at: datetime


class ModelDetail(ModelOut):
    feature_schema: dict[str, Any]
    preprocessing: dict[str, Any]


class ReportOut(ORM):
    id: int
    kind: str
    title: str
    summary: str
    sources: list[dict[str, Any]]
    run_id: int | None
    created_at: datetime


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    session_id: int | None = None
    document_ids: list[int] | None = Field(None, max_length=50)


class SearchIn(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    document_ids: list[int] | None = None
    top_k: int = Field(5, ge=1, le=10)


class RunIn(BaseModel):
    request: str = Field(min_length=3, max_length=2000)
    context: dict[str, Any] = Field(default_factory=dict)


class ReportIn(BaseModel):
    kind: str = Field(pattern="^(dataset|model|rag)$")
    dataset_id: int | None = None
    model_id: int | None = None
    question: str | None = Field(None, max_length=500)


class PredictIn(BaseModel):
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=1000)
