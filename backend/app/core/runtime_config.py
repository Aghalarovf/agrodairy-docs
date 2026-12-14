from dataclasses import dataclass
from datetime import UTC, datetime
import re
import threading
import time

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.system_setting import SystemSetting

_CACHE_TTL_SECONDS = 10.0
FEEDBACK_EMAIL_KEY = "feedback_email"
_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
_cache_lock = threading.Lock()
_cached_settings: "RuntimeSettings | None" = None
_cache_expires_at: float = 0.0

RUNTIME_SETTING_SPECS: dict[str, tuple[int, int]] = {
    "max_global_concurrency": (1, 50),
    "max_user_concurrency": (1, 20),
    "max_heavy_concurrency": (1, 20),
    "max_heavy_user_concurrency": (1, 10),
    "max_upload_mb": (1, 500),
    "max_request_mb": (1, 1000),
    "max_pdf_pages": (1, 10000),
    "max_transfer_mb": (10, 10240),
    "max_transfer_hours": (1, 720),
    "user_max_documents": (1, 1000),
    "user_max_storage_mb": (10, 50000),
    "user_doc_retention_days": (1, 365),
    "login_rate_limit_attempts": (3, 100),
    "login_rate_limit_window_seconds": (30, 3600),
    "jwt_access_expire_minutes": (5, 240),
    "audit_log_retention_days": (1, 365),
}


@dataclass(frozen=True)
class RuntimeSettings:
    max_global_concurrency: int
    max_user_concurrency: int
    max_heavy_concurrency: int
    max_heavy_user_concurrency: int
    max_upload_mb: int
    max_request_mb: int
    max_pdf_pages: int
    max_transfer_mb: int
    max_transfer_hours: int
    user_max_documents: int
    user_max_storage_mb: int
    user_doc_retention_days: int
    login_rate_limit_attempts: int
    login_rate_limit_window_seconds: int
    jwt_access_expire_minutes: int
    audit_log_retention_days: int
    overridden_keys: tuple[str, ...] = ()
    updated_at: datetime | None = None
    updated_by: str | None = None

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_request_bytes(self) -> int:
        return self.max_request_mb * 1024 * 1024

    @property
    def max_transfer_bytes(self) -> int:
        return self.max_transfer_mb * 1024 * 1024

    @property
    def user_max_storage_bytes(self) -> int:
        return self.user_max_storage_mb * 1024 * 1024

    def as_dict(self) -> dict[str, int]:
        return {key: getattr(self, key) for key in RUNTIME_SETTING_SPECS}


def _clamp(value: int, bounds: tuple[int, int]) -> int:
    lo, hi = bounds
    return max(lo, min(hi, value))


def invalidate_runtime_settings_cache() -> None:
    global _cached_settings, _cache_expires_at
    with _cache_lock:
        _cached_settings = None
        _cache_expires_at = 0.0


def get_env_runtime_defaults() -> dict[str, int]:
    settings = get_settings()
    return {
        key: _clamp(int(getattr(settings, key)), bounds)
        for key, bounds in RUNTIME_SETTING_SPECS.items()
    }


def _build_runtime_settings(
    values: dict[str, int],
    *,
    overridden_keys: tuple[str, ...] = (),
    updated_at: datetime | None = None,
    updated_by: str | None = None,
) -> RuntimeSettings:
    merged = dict(values)
    if merged["max_user_concurrency"] > merged["max_global_concurrency"]:
        merged["max_user_concurrency"] = merged["max_global_concurrency"]
    if merged["max_heavy_concurrency"] > merged["max_global_concurrency"]:
        merged["max_heavy_concurrency"] = merged["max_global_concurrency"]
    if merged["max_heavy_user_concurrency"] > merged["max_heavy_concurrency"]:
        merged["max_heavy_user_concurrency"] = merged["max_heavy_concurrency"]
    if merged["max_request_mb"] < merged["max_upload_mb"]:
        merged["max_request_mb"] = merged["max_upload_mb"]
    return RuntimeSettings(
        **merged,
        overridden_keys=overridden_keys,
        updated_at=updated_at,
        updated_by=updated_by,
    )


def get_runtime_settings(db: Session | None = None, *, force_refresh: bool = False) -> RuntimeSettings:
    global _cached_settings, _cache_expires_at
    now_mono = time.monotonic()
    if not force_refresh:
        with _cache_lock:
            if _cached_settings is not None and now_mono < _cache_expires_at:
                return _cached_settings

    defaults = get_env_runtime_defaults()
    merged = dict(defaults)
    overridden: list[str] = []
    latest_at: datetime | None = None
    latest_by: str | None = None

    own_db = db is None
    session = db
    try:
        if own_db:
            session = SessionLocal()
        rows = list(session.scalars(select(SystemSetting)))
        for row in rows:
            bounds = RUNTIME_SETTING_SPECS.get(row.key)
            if bounds is None:
                continue
            try:
                parsed = int(row.value)
            except (TypeError, ValueError):
                continue
            lo, hi = bounds
            if parsed < lo or parsed > hi:
                continue
            merged[row.key] = parsed
            if parsed != defaults[row.key]:
                overridden.append(row.key)
            if row.updated_at and (latest_at is None or row.updated_at > latest_at):
                latest_at = row.updated_at
                latest_by = row.updated_by
    except (SQLAlchemyError, Exception):
        # Fallback cleanly to .env defaults if table does not exist yet (e.g. isolated unit tests).
        return _build_runtime_settings(defaults)
    finally:
        if own_db and session is not None:
            session.close()

    runtime = _build_runtime_settings(
        merged,
        overridden_keys=tuple(sorted(overridden)),
        updated_at=latest_at,
        updated_by=latest_by,
    )
    with _cache_lock:
        _cached_settings = runtime
        _cache_expires_at = time.monotonic() + _CACHE_TTL_SECONDS
    return runtime


def update_runtime_settings(
    db: Session,
    updates: dict[str, int],
    *,
    updated_by: str,
) -> tuple[RuntimeSettings, dict[str, dict[str, int]]]:
    current = get_runtime_settings(db, force_refresh=True)
    current_map = current.as_dict()
    defaults = get_env_runtime_defaults()
    candidate = dict(current_map)

    for key, val in updates.items():
        if key not in RUNTIME_SETTING_SPECS:
            raise ValueError(f"Unsupported setting key: {key}")
        lo, hi = RUNTIME_SETTING_SPECS[key]
        if not isinstance(val, int) or isinstance(val, bool) or val < lo or val > hi:
            raise ValueError(f"{key} must be an integer between {lo} and {hi}")
        candidate[key] = val

    if candidate["max_user_concurrency"] > candidate["max_global_concurrency"]:
        raise ValueError("max_user_concurrency cannot exceed max_global_concurrency")
    if candidate["max_request_mb"] < candidate["max_upload_mb"]:
        raise ValueError("max_request_mb must be greater than or equal to max_upload_mb")

    changes: dict[str, dict[str, int]] = {}
    for key, new_val in candidate.items():
        old_val = current_map[key]
        if new_val != old_val:
            changes[key] = {"before": old_val, "after": new_val}

    existing_rows = {row.key: row for row in db.scalars(select(SystemSetting))}
    for key, new_val in candidate.items():
        if new_val == defaults[key]:
            if key in existing_rows:
                db.delete(existing_rows[key])
        else:
            row = existing_rows.get(key)
            if row is None:
                db.add(SystemSetting(key=key, value=str(new_val), updated_by=updated_by))
            else:
                row.value = str(new_val)
                row.updated_by = updated_by
                row.updated_at = datetime.now(UTC)

    db.commit()
    invalidate_runtime_settings_cache()
    refreshed = get_runtime_settings(db, force_refresh=True)
    return refreshed, changes


def reset_runtime_settings(db: Session) -> RuntimeSettings:
    db.execute(delete(SystemSetting).where(SystemSetting.key != FEEDBACK_EMAIL_KEY))
    db.commit()
    invalidate_runtime_settings_cache()
    return get_runtime_settings(db, force_refresh=True)


def get_feedback_email(db: Session | None = None) -> tuple[str, datetime | None, str | None]:
    default_email = get_settings().feedback_email
    own_db = db is None
    session = db
    try:
        if own_db:
            session = SessionLocal()
        row = session.get(SystemSetting, FEEDBACK_EMAIL_KEY)
        if row and row.value and _EMAIL_RE.match(row.value.strip()):
            return row.value.strip(), row.updated_at, row.updated_by
    except (SQLAlchemyError, Exception):
        return default_email, None, None
    finally:
        if own_db and session is not None:
            session.close()
    return default_email, None, None


def update_feedback_email(db: Session, email: str, *, updated_by: str) -> tuple[str, datetime, str]:
    clean = (email or "").strip().lower()
    if not clean or len(clean) > 255 or not _EMAIL_RE.match(clean):
        raise ValueError("Invalid email address")
    now = datetime.now(UTC)
    row = db.get(SystemSetting, FEEDBACK_EMAIL_KEY)
    if row is None:
        db.add(SystemSetting(key=FEEDBACK_EMAIL_KEY, value=clean, updated_by=updated_by, updated_at=now))
    else:
        row.value = clean
        row.updated_by = updated_by
        row.updated_at = now
    db.commit()
    return clean, now, updated_by
