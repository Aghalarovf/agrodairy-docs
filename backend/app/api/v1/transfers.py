from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
import secrets
import uuid

from fastapi import APIRouter, Cookie, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import StreamingResponse
import jwt
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, verify_csrf
from app.core.audit_logger import get_audit_logger
from app.core.crypto import decrypt_file_stream, encrypt_stream_to_file
from app.core.database import as_utc, get_db
from app.core.rate_limit import check_login_rate_limit, record_login_failure
from app.core.runtime_config import get_runtime_settings
from app.core.security import decode_access_token, hash_password, hash_token, verify_password
from app.models.transfer import FileTransfer
from app.models.user import User
from app.schemas.transfer import TransferCreatedResponse, TransferOut, TransferPublicInfo
from app.utils.files import content_disposition_header, sanitize_display_filename
from app.utils.storage import resolve_transfer_path

router = APIRouter(prefix="/transfers", tags=["transfers"])

_MAX_ACTIVE_TRANSFERS_PER_USER = 20


def _to_transfer_out(t: FileTransfer) -> TransferOut:
    return TransferOut(
        id=t.id,
        display_name=t.display_name,
        size_bytes=t.size_bytes,
        sha256=t.sha256,
        has_password=bool(t.password_hash),
        require_auth=t.require_auth,
        max_downloads=t.max_downloads,
        download_count=t.download_count,
        note=t.note,
        is_revoked=t.is_revoked,
        created_at=t.created_at,
        expires_at=t.expires_at,
    )


def _optional_user(access_token: str | None, db: Session) -> User | None:
    if not access_token:
        return None
    try:
        payload = decode_access_token(access_token)
        user = db.get(User, str(payload["sub"]))
        return user if user and user.is_active else None
    except jwt.PyJWTError:
        return None


def _get_active_transfer(db: Session, share_token: str) -> FileTransfer:
    transfer = db.scalar(select(FileTransfer).where(FileTransfer.token_hash == hash_token(share_token)))
    now = datetime.now(UTC)
    if not transfer or transfer.is_revoked or as_utc(transfer.expires_at) < now or transfer.download_count >= transfer.max_downloads:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transfer link expired or unavailable")
    return transfer


async def _upload_chunks(upload: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await upload.read(1024 * 1024):
        yield chunk


@router.post("", response_model=TransferCreatedResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
async def create_transfer(
    request: Request,
    file: UploadFile = File(...),
    expires_hours: int = Form(default=24),
    max_downloads: int = Form(default=1),
    access_password: str = Form(default=""),
    require_auth: bool = Form(default=True),
    note: str = Form(default=""),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransferCreatedResponse:
    runtime = get_runtime_settings(db)
    now_check = datetime.now(UTC)
    active_count = int(
        db.scalar(
            select(func.count(FileTransfer.id)).where(
                FileTransfer.owner_id == current_user.id,
                FileTransfer.is_revoked.is_(False),
                FileTransfer.expires_at >= now_check,
                FileTransfer.download_count < FileTransfer.max_downloads,
            )
        )
        or 0
    )
    if active_count >= _MAX_ACTIVE_TRANSFERS_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Maximum active transfers limit reached ({_MAX_ACTIVE_TRANSFERS_PER_USER}). Revoke an existing transfer first.",
        )

    if expires_hours < 1 or expires_hours > runtime.max_transfer_hours:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Expiry must be between 1 and {runtime.max_transfer_hours} hours",
        )
    if max_downloads < 1 or max_downloads > 100:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="max_downloads must be between 1 and 100")

    clean_pwd = access_password.strip()
    if clean_pwd and len(clean_pwd) < 8:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Transfer password must be at least 8 characters")

    stored_filename = f"{uuid.uuid4().hex}.enc"
    dest_path = resolve_transfer_path(stored_filename)

    try:
        size_bytes, sha256 = await encrypt_stream_to_file(
            _upload_chunks(file),
            dest_path,
            max_bytes=runtime.max_transfer_bytes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)) from exc

    share_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    display_name = sanitize_display_filename(file.filename, "transfer.bin")

    transfer = FileTransfer(
        owner_id=current_user.id,
        token_hash=hash_token(share_token),
        display_name=display_name,
        stored_filename=stored_filename,
        mime_type="application/octet-stream",
        size_bytes=size_bytes,
        sha256=sha256,
        password_hash=hash_password(clean_pwd) if clean_pwd else None,
        require_auth=require_auth,
        max_downloads=max_downloads,
        note=note.strip()[:300] or None,
        created_at=now,
        expires_at=now + timedelta(hours=expires_hours),
    )
    db.add(transfer)
    db.commit()
    db.refresh(transfer)

    get_audit_logger().write(
        event="transfer_create",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        auth_source=current_user.auth_source.value,
        ip=get_client_ip(request),
        tool="secure_transfer",
        input_files=1,
        input_bytes=size_bytes,
        meta={
            "transfer_id": transfer.id,
            "max_downloads": max_downloads,
            "expires_hours": expires_hours,
            "require_auth": require_auth,
            "has_password": bool(clean_pwd),
        },
    )

    out = _to_transfer_out(transfer)
    return TransferCreatedResponse(**out.model_dump(), share_token=share_token)


@router.get("", response_model=list[TransferOut])
def list_my_transfers(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TransferOut]:
    rows = list(
        db.scalars(
            select(FileTransfer)
            .where(FileTransfer.owner_id == current_user.id)
            .order_by(FileTransfer.created_at.desc())
        )
    )
    return [_to_transfer_out(r) for r in rows]


@router.delete("/{transfer_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(verify_csrf)])
def revoke_transfer(
    transfer_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    transfer = db.scalar(
        select(FileTransfer).where(FileTransfer.id == transfer_id, FileTransfer.owner_id == current_user.id)
    )
    if not transfer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transfer not found")

    try:
        resolve_transfer_path(transfer.stored_filename).unlink(missing_ok=True)
    except Exception:
        pass
    transfer.is_revoked = True
    db.commit()

    get_audit_logger().write(
        event="transfer_revoke",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        ip=get_client_ip(request),
        tool="secure_transfer",
        meta={"transfer_id": transfer_id},
    )


@router.get("/share/{share_token}", response_model=TransferPublicInfo)
def get_share_info(
    share_token: str,
    access_token: str | None = Cookie(default=None, alias="access_token"),
    db: Session = Depends(get_db),
) -> TransferPublicInfo:
    transfer = _get_active_transfer(db, share_token)
    caller = _optional_user(access_token, db)
    if transfer.require_auth and not caller:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in required to access this transfer")

    sender = db.get(User, transfer.owner_id)
    return TransferPublicInfo(
        display_name=transfer.display_name,
        size_bytes=transfer.size_bytes,
        has_password=bool(transfer.password_hash),
        require_auth=transfer.require_auth,
        remaining_downloads=max(0, transfer.max_downloads - transfer.download_count),
        note=transfer.note,
        expires_at=transfer.expires_at,
        sender_name=(sender.full_name or sender.username) if sender else "Unknown",
    )


@router.post("/share/{share_token}/verify")
def verify_share_access(
    share_token: str,
    request: Request,
    password: str = Form(default=""),
    access_token: str | None = Cookie(default=None, alias="access_token"),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    ip = get_client_ip(request)
    rate_key = f"share_pwd:{hash_token(share_token)[:16]}:{ip}"
    allowed, retry_after = check_login_rate_limit(rate_key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {retry_after}s",
        )
    transfer = _get_active_transfer(db, share_token)
    caller = _optional_user(access_token, db)
    if transfer.require_auth and not caller:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in required")
    if transfer.password_hash:
        if not password.strip() or not verify_password(password.strip(), transfer.password_hash):
            record_login_failure(rate_key)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid transfer password")
    return {"ok": True}


@router.post("/share/{share_token}/download")
def download_share(
    share_token: str,
    request: Request,
    password: str = Form(default=""),
    x_transfer_password: str | None = Header(default=None, alias="X-Transfer-Password"),
    access_token: str | None = Cookie(default=None, alias="access_token"),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    ip = get_client_ip(request)
    audit = get_audit_logger()
    rate_key = f"share_pwd:{hash_token(share_token)[:16]}:{ip}"
    allowed, retry_after = check_login_rate_limit(rate_key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {retry_after}s",
        )
    transfer = _get_active_transfer(db, share_token)
    caller = _optional_user(access_token, db)

    if transfer.require_auth and not caller:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in required to download")

    if transfer.password_hash:
        supplied = (x_transfer_password or password or "").strip()
        if not supplied or not verify_password(supplied, transfer.password_hash):
            record_login_failure(rate_key)
            audit.write(
                event="transfer_download",
                status="failed",
                user_id=caller.id if caller else None,
                username=caller.username if caller else "anonymous_intranet",
                ip=ip,
                tool="secure_transfer",
                error="Invalid transfer password",
                meta={"transfer_id": transfer.id},
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid transfer password")

    enc_path = resolve_transfer_path(transfer.stored_filename)
    if not enc_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Encrypted file is no longer available")

    # H3 / F-10: Atomically claim a download slot to prevent concurrent max_downloads bypass.
    claim = db.execute(
        update(FileTransfer)
        .where(
            FileTransfer.id == transfer.id,
            FileTransfer.is_revoked.is_(False),
            FileTransfer.download_count < FileTransfer.max_downloads,
        )
        .values(download_count=FileTransfer.download_count + 1)
        .execution_options(synchronize_session=False)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transfer link expired or unavailable")
    db.commit()
    db.refresh(transfer)
    burn_after = transfer.download_count >= transfer.max_downloads
    if burn_after:
        transfer.is_revoked = True
        db.commit()

    audit.write(
        event="transfer_download",
        status="success",
        user_id=caller.id if caller else None,
        username=caller.username if caller else "anonymous_intranet",
        role=caller.role.value if caller else None,
        ip=ip,
        tool="secure_transfer",
        output_bytes=transfer.size_bytes,
        meta={
            "transfer_id": transfer.id,
            "download_count": transfer.download_count,
            "max_downloads": transfer.max_downloads,
            "burned": burn_after,
        },
    )

    def _stream_and_cleanup():
        try:
            yield from decrypt_file_stream(enc_path)
        finally:
            if burn_after:
                enc_path.unlink(missing_ok=True)

    return StreamingResponse(
        _stream_and_cleanup(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": content_disposition_header(transfer.display_name),
            "Content-Length": str(transfer.size_bytes),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )
