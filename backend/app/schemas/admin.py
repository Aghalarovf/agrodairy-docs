from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SystemStatusResponse(BaseModel):
    active_jobs: int
    queued_jobs: int
    max_global_concurrency: int
    max_user_concurrency: int
    ad_enabled: bool
    auth_mode: str
    total_users: int
    total_documents: int


class AuditLogQueryResponse(BaseModel):
    available_dates: list[str]
    entries: list[dict[str, Any]]


class RuntimeSettingsValues(BaseModel):
    max_global_concurrency: int = Field(..., ge=1, le=50)
    max_user_concurrency: int = Field(..., ge=1, le=20)
    max_upload_mb: int = Field(..., ge=1, le=500)
    max_request_mb: int = Field(..., ge=1, le=1000)
    max_pdf_pages: int = Field(..., ge=1, le=10000)
    max_transfer_mb: int = Field(..., ge=10, le=10240)
    max_transfer_hours: int = Field(..., ge=1, le=720)
    user_max_documents: int = Field(..., ge=1, le=1000)
    user_max_storage_mb: int = Field(..., ge=10, le=50000)
    user_doc_retention_days: int = Field(..., ge=1, le=365)
    login_rate_limit_attempts: int = Field(..., ge=3, le=100)
    login_rate_limit_window_seconds: int = Field(..., ge=30, le=3600)
    jwt_access_expire_minutes: int = Field(..., ge=5, le=240)
    audit_log_retention_days: int = Field(..., ge=1, le=365)


class RuntimeSettingsResponse(BaseModel):
    values: RuntimeSettingsValues
    defaults: RuntimeSettingsValues
    overridden_keys: list[str]
    updated_at: datetime | None = None
    updated_by: str | None = None


class RuntimeSettingsUpdateRequest(BaseModel):
    max_global_concurrency: int | None = Field(default=None, ge=1, le=50)
    max_user_concurrency: int | None = Field(default=None, ge=1, le=20)
    max_upload_mb: int | None = Field(default=None, ge=1, le=500)
    max_request_mb: int | None = Field(default=None, ge=1, le=1000)
    max_pdf_pages: int | None = Field(default=None, ge=1, le=10000)
    max_transfer_mb: int | None = Field(default=None, ge=10, le=10240)
    max_transfer_hours: int | None = Field(default=None, ge=1, le=720)
    user_max_documents: int | None = Field(default=None, ge=1, le=1000)
    user_max_storage_mb: int | None = Field(default=None, ge=10, le=50000)
    user_doc_retention_days: int | None = Field(default=None, ge=1, le=365)
    login_rate_limit_attempts: int | None = Field(default=None, ge=3, le=100)
    login_rate_limit_window_seconds: int | None = Field(default=None, ge=30, le=3600)
    jwt_access_expire_minutes: int | None = Field(default=None, ge=5, le=240)
    audit_log_retention_days: int | None = Field(default=None, ge=1, le=365)
