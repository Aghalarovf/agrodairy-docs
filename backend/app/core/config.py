from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILES = (str(_PROJECT_ROOT / ".env"), ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILES, env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "production", "test"] = "production"
    app_name: str = "AgroDairy Docs"

    secret_key: str = Field(..., min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_access_expire_minutes: int = 15
    jwt_refresh_expire_days: int = 7
    cookie_secure: bool = True
    cors_origins: str = "http://localhost:3000"

    database_url: str = "postgresql+psycopg://pdfstudio:pdfstudio@postgres:5432/pdfstudio"
    valkey_url: str = "redis://valkey:6379/0"
    queue_backend: Literal["celery", "local"] = "celery"

    auth_mode: Literal["ad_with_fallback", "ad_only", "local_only"] = "ad_with_fallback"
    ad_enabled: bool = False
    ad_server_uri: str = ""
    ad_use_tls: bool = True
    ad_ca_cert_path: str = ""
    ad_domain: str = ""
    ad_base_dn: str = ""
    ad_user_search_filter: str = "(sAMAccountName={username})"
    ad_admin_group_dn: str = ""
    ad_timeout_seconds: int = 5

    sso_microsoft_enabled: bool = False
    sso_microsoft_tenant_id: str = ""
    sso_microsoft_client_id: str = ""
    sso_microsoft_client_secret: str = ""
    sso_microsoft_redirect_uri: str = ""
    sso_microsoft_admin_group_id: str = ""
    sso_microsoft_allowed_domains: str = ""
    sso_frontend_base_url: str = ""

    initial_admin_username: str = "admin"
    initial_admin_password: str = ""
    initial_admin_fullname: str = "System Administrator"

    max_global_concurrency: int = Field(default=16, ge=1, le=200)
    max_user_concurrency: int = Field(default=6, ge=1, le=50)
    max_heavy_concurrency: int = Field(default=3, ge=1, le=50)
    max_heavy_user_concurrency: int = Field(default=2, ge=1, le=20)
    max_upload_mb: int = Field(default=50, ge=1, le=500)
    max_request_mb: int = Field(default=150, ge=1, le=1000)
    max_transfer_mb: int = Field(default=2048, ge=10, le=10240)
    max_transfer_hours: int = Field(default=168, ge=1, le=720)
    max_pdf_pages: int = Field(default=1000, ge=1, le=10000)

    user_doc_retention_days: int = Field(default=14, ge=1, le=365)
    user_max_documents: int = Field(default=50, ge=1, le=1000)
    user_max_storage_mb: int = Field(default=500, ge=10, le=50000)
    audit_log_retention_days: int = Field(default=14, ge=1, le=365)

    login_rate_limit_attempts: int = 10
    login_rate_limit_window_seconds: int = 300

    storage_root: Path = Path("/app/storage")
    feedback_email: str = "support@agrodairy.az"

    @field_validator("secret_key")
    @classmethod
    def reject_placeholder_secret(cls, v: str) -> str:
        if "CHANGE_ME" in v:
            raise ValueError("SECRET_KEY must be replaced with a cryptographically strong value")
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def uploads_dir(self) -> Path:
        return self.storage_root / "uploads"

    @property
    def documents_dir(self) -> Path:
        return self.storage_root / "documents"

    @property
    def transfers_dir(self) -> Path:
        return self.storage_root / "transfers"

    @property
    def logs_dir(self) -> Path:
        return self.storage_root / "logs"

    @property
    def max_transfer_bytes(self) -> int:
        return self.max_transfer_mb * 1024 * 1024

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_request_bytes(self) -> int:
        return self.max_request_mb * 1024 * 1024

    @property
    def user_max_storage_bytes(self) -> int:
        return self.user_max_storage_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
