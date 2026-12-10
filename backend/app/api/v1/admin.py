import shutil

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, require_admin, verify_csrf
from app.core.audit_logger import get_audit_logger
from app.core.config import get_settings
from app.core.database import get_db
from app.core.runtime_config import (
    RuntimeSettings,
    get_env_runtime_defaults,
    get_runtime_settings,
    reset_runtime_settings,
    update_runtime_settings,
)
from app.core.security import hash_password, validate_password_policy
from app.models.direct_transfer import DirectTransfer
from app.models.document import Document
from app.models.token import RefreshToken
from app.models.transfer import FileTransfer
from app.models.user import AuthSource, User, UserRole
from app.schemas.admin import (
    AuditLogQueryResponse,
    RuntimeSettingsResponse,
    RuntimeSettingsUpdateRequest,
    RuntimeSettingsValues,
    SystemStatusResponse,
)
from app.schemas.auth import UserProfile
from app.schemas.user import AdminCreateUserRequest, AdminUpdateUserRequest
from app.utils.storage import resolve_transfer_path, user_documents_dir
from app.workers.dispatcher import get_system_concurrency_snapshot
from app.workers.local_queue import local_queue

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin), Depends(verify_csrf)])


def _to_runtime_response(runtime: RuntimeSettings) -> RuntimeSettingsResponse:
    return RuntimeSettingsResponse(
        values=RuntimeSettingsValues(**runtime.as_dict()),
        defaults=RuntimeSettingsValues(**get_env_runtime_defaults()),
        overridden_keys=list(runtime.overridden_keys),
        updated_at=runtime.updated_at,
        updated_by=runtime.updated_by,
    )


@router.get("/status", response_model=SystemStatusResponse)
def system_status(db: Session = Depends(get_db)) -> SystemStatusResponse:
    settings = get_settings()
    runtime = get_runtime_settings(db)
    active, queued = get_system_concurrency_snapshot()
    total_users = int(db.scalar(select(func.count(User.id))) or 0)
    total_documents = int(db.scalar(select(func.count(Document.id))) or 0)
    return SystemStatusResponse(
        active_jobs=active,
        queued_jobs=queued,
        max_global_concurrency=runtime.max_global_concurrency,
        max_user_concurrency=runtime.max_user_concurrency,
        ad_enabled=settings.ad_enabled,
        auth_mode=settings.auth_mode,
        total_users=total_users,
        total_documents=total_documents,
    )


@router.get("/settings", response_model=RuntimeSettingsResponse)
def get_admin_settings(db: Session = Depends(get_db)) -> RuntimeSettingsResponse:
    return _to_runtime_response(get_runtime_settings(db, force_refresh=True))


@router.patch("/settings", response_model=RuntimeSettingsResponse)
def update_admin_settings(
    payload: RuntimeSettingsUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> RuntimeSettingsResponse:
    updates = payload.model_dump(exclude_none=True)
    if not updates:
        return _to_runtime_response(get_runtime_settings(db, force_refresh=True))
    try:
        runtime, changes = update_runtime_settings(db, updates, updated_by=admin.username)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if get_settings().queue_backend == "local":
        local_queue.trigger_drain()

    if changes:
        get_audit_logger().write(
            event="admin_settings_update",
            status="success",
            user_id=admin.id,
            username=admin.username,
            role=admin.role.value,
            ip=get_client_ip(request),
            meta={"changes": changes},
        )
    return _to_runtime_response(runtime)


@router.post("/settings/reset", response_model=RuntimeSettingsResponse)
def reset_admin_settings(
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> RuntimeSettingsResponse:
    runtime = reset_runtime_settings(db)
    if get_settings().queue_backend == "local":
        local_queue.trigger_drain()

    get_audit_logger().write(
        event="admin_settings_reset",
        status="success",
        user_id=admin.id,
        username=admin.username,
        role=admin.role.value,
        ip=get_client_ip(request),
    )
    return _to_runtime_response(runtime)


@router.get("/users", response_model=list[UserProfile])
def list_users(db: Session = Depends(get_db)) -> list[UserProfile]:
    users = list(db.scalars(select(User).order_by(User.created_at.desc())))
    return [UserProfile.model_validate(u) for u in users]


@router.post("/users", response_model=UserProfile, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: AdminCreateUserRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserProfile:
    normalized = payload.username.strip().lower()
    if db.scalar(select(User).where(User.username == normalized)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")
    try:
        validate_password_policy(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    user = User(
        username=normalized,
        full_name=payload.full_name.strip(),
        email=payload.email.strip() if payload.email else None,
        password_hash=hash_password(payload.password),
        role=payload.role,
        auth_source=AuthSource.LOCAL,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    get_audit_logger().write(
        event="admin_user_create",
        status="success",
        user_id=admin.id,
        username=admin.username,
        role=admin.role.value,
        ip=get_client_ip(request),
        meta={"target_user": user.username, "target_role": user.role.value},
    )
    return UserProfile.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserProfile)
def update_user(
    user_id: str,
    payload: AdminUpdateUserRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserProfile:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.id == admin.id and (payload.role == UserRole.USER or payload.is_active is False):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot demote or disable yourself")

    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.email is not None:
        user.email = payload.email.strip() or None
    if payload.role is not None:
        user.role = payload.role
    revoke_sessions = False
    if payload.is_active is not None:
        user.is_active = payload.is_active
        if not payload.is_active:
            revoke_sessions = True
    if payload.new_password is not None:
        if user.auth_source != AuthSource.LOCAL:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot reset AD user password")
        try:
            validate_password_policy(payload.new_password)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        user.password_hash = hash_password(payload.new_password)
        revoke_sessions = True

    if revoke_sessions:
        db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True))

    db.commit()
    db.refresh(user)
    get_audit_logger().write(
        event="admin_user_update",
        status="success",
        user_id=admin.id,
        username=admin.username,
        role=admin.role.value,
        ip=get_client_ip(request),
        meta={"target_user": user.username, "role": user.role.value, "is_active": user.is_active},
    )
    return UserProfile.model_validate(user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete yourself")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    target_name = user.username

    # Clean up on-disk documents and encrypted transfers belonging to this user.
    try:
        shutil.rmtree(user_documents_dir(user.id), ignore_errors=True)
    except Exception:
        pass
    for tr in db.scalars(select(FileTransfer).where(FileTransfer.owner_id == user.id)):
        try:
            resolve_transfer_path(tr.stored_filename).unlink(missing_ok=True)
        except Exception:
            pass
    for dt in db.scalars(
        select(DirectTransfer).where(
            or_(DirectTransfer.sender_id == user.id, DirectTransfer.recipient_id == user.id),
            DirectTransfer.stored_filename.is_not(None),
        )
    ):
        try:
            if dt.stored_filename:
                resolve_transfer_path(dt.stored_filename).unlink(missing_ok=True)
        except Exception:
            pass

    db.delete(user)
    db.commit()

    get_audit_logger().write(
        event="admin_user_delete",
        status="success",
        user_id=admin.id,
        username=admin.username,
        role=admin.role.value,
        ip=get_client_ip(request),
        meta={"target_user": target_name},
    )


@router.get("/logs", response_model=AuditLogQueryResponse)
def query_audit_logs(
    day: str | None = Query(default=None),
    username: str | None = Query(default=None),
    tool: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=1000),
) -> AuditLogQueryResponse:
    audit = get_audit_logger()
    try:
        entries = audit.query(day_str=day, username=username, tool=tool, status=status_filter, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AuditLogQueryResponse(available_dates=audit.list_available_dates(), entries=entries)


@router.get("/logs/{day}/download")
def download_audit_log(day: str) -> FileResponse:
    audit = get_audit_logger()
    try:
        target = audit.resolve_log_file(day)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format") from exc
    if not target.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Log file not found")
    return FileResponse(
        path=str(target),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="audit-{day}.jsonl"',
            "X-Content-Type-Options": "nosniff",
        },
    )
