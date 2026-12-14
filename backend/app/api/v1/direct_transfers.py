from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
import hmac
import re
import uuid

from fastapi import APIRouter, Cookie, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, verify_csrf
from app.core.audit_logger import get_audit_logger
from app.core.crypto import decrypt_file_stream, encrypt_stream_to_file
from app.core.database import as_utc, get_db
from app.core.rate_limit import (
    check_login_rate_limit,
    record_login_failure,
)
from app.core.runtime_config import get_runtime_settings
from app.models.direct_transfer import DirectTransfer, DirectTransferStatus
from app.models.user import User, generate_transfer_code
from app.schemas.transfer import (
    DirectTransferFeedResponse,
    DirectTransferOut,
    DirectTransferRequestIn,
)
from app.utils.files import content_disposition_header, sanitize_display_filename
from app.utils.storage import resolve_transfer_path

router = APIRouter(prefix="/transfers/direct", tags=["direct-transfers"])

_DIGITS_RE = re.compile(r"\D+")
_MAX_ACTIVE_DIRECT_OUTGOING_PER_USER = 10
_ACTIVE_STATUSES = (
    DirectTransferStatus.PENDING_APPROVAL,
    DirectTransferStatus.ACCEPTED,
    DirectTransferStatus.UPLOADING,
    DirectTransferStatus.READY,
)


def _normalize_code(raw: str) -> str:
    digits = _DIGITS_RE.sub("", raw or "")
    if len(digits) != 9:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Transfer code must be 9 digits (XXX-XXX-XXX)")
    return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"


def _ensure_code(db: Session, user: User) -> str:
    if user.transfer_code:
        return user.transfer_code
    for _ in range(10):
        code = generate_transfer_code()
        if not db.scalar(select(User).where(User.transfer_code == code)):
            user.transfer_code = code
            db.commit()
            db.refresh(user)
            return code
    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not allocate transfer code")


def _to_out(
    db: Session,
    item: DirectTransfer,
    viewer_id: str,
    *,
    peer: User | None = None,
) -> DirectTransferOut:
    is_outgoing = item.sender_id == viewer_id
    resolved_peer = peer if peer is not None else db.get(User, item.recipient_id if is_outgoing else item.sender_id)
    return DirectTransferOut(
        id=item.id,
        direction="outgoing" if is_outgoing else "incoming",
        peer_username=resolved_peer.username if resolved_peer else "unknown",
        peer_full_name=(resolved_peer.full_name or resolved_peer.username) if resolved_peer else "Unknown",
        peer_code=(resolved_peer.transfer_code or "") if resolved_peer else "",
        display_name=item.display_name,
        declared_bytes=item.declared_bytes,
        note=item.note,
        status=item.status,
        created_at=item.created_at,
        updated_at=item.updated_at,
        expires_at=item.expires_at,
    )


def _expire_stale_for_user(db: Session, user_id: str) -> None:
    now = datetime.now(UTC)
    rows = list(
        db.scalars(
            select(DirectTransfer).where(
                or_(DirectTransfer.sender_id == user_id, DirectTransfer.recipient_id == user_id),
                DirectTransfer.status.in_(_ACTIVE_STATUSES),
            )
        )
    )
    changed = False
    for row in rows:
        if as_utc(row.expires_at) < now:
            if row.stored_filename:
                try:
                    resolve_transfer_path(row.stored_filename).unlink(missing_ok=True)
                except Exception:
                    pass
                row.stored_filename = None
            row.status = DirectTransferStatus.EXPIRED
            row.updated_at = now
            changed = True
    if changed:
        db.commit()


async def _upload_chunks(upload: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await upload.read(1024 * 1024):
        yield chunk


@router.get("/badge")
def get_direct_badge(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    now = datetime.now(UTC)
    pending_count = int(
        db.scalar(
            select(func.count(DirectTransfer.id)).where(
                DirectTransfer.recipient_id == current_user.id,
                DirectTransfer.status.in_(
                    (DirectTransferStatus.PENDING_APPROVAL, DirectTransferStatus.READY)
                ),
                DirectTransfer.expires_at >= now,
            )
        )
        or 0
    )
    return {"pending_incoming_count": pending_count}


@router.get("/feed", response_model=DirectTransferFeedResponse)
def get_direct_feed(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DirectTransferFeedResponse:
    my_code = _ensure_code(db, current_user)
    _expire_stale_for_user(db, current_user.id)

    incoming_rows = list(
        db.scalars(
            select(DirectTransfer)
            .where(DirectTransfer.recipient_id == current_user.id)
            .order_by(DirectTransfer.created_at.desc())
            .limit(30)
        )
    )
    outgoing_rows = list(
        db.scalars(
            select(DirectTransfer)
            .where(DirectTransfer.sender_id == current_user.id)
            .order_by(DirectTransfer.created_at.desc())
            .limit(30)
        )
    )
    peer_ids = {r.sender_id for r in incoming_rows} | {r.recipient_id for r in outgoing_rows}
    peers_by_id = (
        {u.id: u for u in db.scalars(select(User).where(User.id.in_(peer_ids)))}
        if peer_ids
        else {}
    )
    pending_count = sum(
        1
        for r in incoming_rows
        if r.status in (DirectTransferStatus.PENDING_APPROVAL, DirectTransferStatus.READY)
    )

    return DirectTransferFeedResponse(
        my_code=my_code,
        incoming=[_to_out(db, r, current_user.id, peer=peers_by_id.get(r.sender_id)) for r in incoming_rows],
        outgoing=[_to_out(db, r, current_user.id, peer=peers_by_id.get(r.recipient_id)) for r in outgoing_rows],
        pending_incoming_count=pending_count,
    )


@router.post("/code/rotate", dependencies=[Depends(verify_csrf)])
def rotate_my_code(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    for _ in range(10):
        code = generate_transfer_code()
        if not db.scalar(select(User).where(User.transfer_code == code)):
            current_user.transfer_code = code
            db.commit()
            get_audit_logger().write(
                event="direct_code_rotate",
                status="success",
                user_id=current_user.id,
                username=current_user.username,
                role=current_user.role.value,
                ip=get_client_ip(request),
                tool="direct_transfer",
            )
            return {"my_code": code}
    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Could not rotate code")


@router.post("/request", response_model=DirectTransferOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def create_direct_request(
    payload: DirectTransferRequestIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DirectTransferOut:
    runtime = get_runtime_settings(db)
    if payload.size_bytes > runtime.max_transfer_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum transfer size ({runtime.max_transfer_mb} MB)",
        )

    rate_key = f"direct_code:{current_user.id}"
    allowed, retry_after = check_login_rate_limit(rate_key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many invalid code attempts. Try again in {retry_after}s",
        )

    code = _normalize_code(payload.recipient_code)
    recipient = db.scalar(select(User).where(User.transfer_code == code, User.is_active.is_(True)))
    if not recipient:
        record_login_failure(rate_key)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid or unavailable transfer code")
    if recipient.id == current_user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot send a direct transfer to your own code")

    # Security (F-09): Do NOT reset rate-limit failures on a valid code lookup,
    # otherwise an attacker can reset their counter after every 4 guesses using a known code.
    now = datetime.now(UTC)
    active_outgoing = int(
        db.scalar(
            select(func.count(DirectTransfer.id)).where(
                DirectTransfer.sender_id == current_user.id,
                DirectTransfer.status.in_(_ACTIVE_STATUSES),
                DirectTransfer.expires_at >= now,
            )
        )
        or 0
    )
    if active_outgoing >= _MAX_ACTIVE_DIRECT_OUTGOING_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Maximum active outgoing direct transfers reached ({_MAX_ACTIVE_DIRECT_OUTGOING_PER_USER})",
        )

    item = DirectTransfer(
        sender_id=current_user.id,
        recipient_id=recipient.id,
        display_name=sanitize_display_filename(payload.filename, "file.bin"),
        declared_bytes=payload.size_bytes,
        note=payload.note.strip()[:300] or None,
        status=DirectTransferStatus.PENDING_APPROVAL,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(minutes=15),
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    get_audit_logger().write(
        event="direct_transfer_request",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        ip=get_client_ip(request),
        tool="direct_transfer",
        input_files=1,
        input_bytes=payload.size_bytes,
        meta={"transfer_id": item.id, "recipient": recipient.username},
    )
    return _to_out(db, item, current_user.id)


@router.post("/{transfer_id}/accept", response_model=DirectTransferOut, dependencies=[Depends(verify_csrf)])
def accept_direct_request(
    transfer_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DirectTransferOut:
    item = db.scalar(
        select(DirectTransfer).where(DirectTransfer.id == transfer_id, DirectTransfer.recipient_id == current_user.id)
    )
    now = datetime.now(UTC)
    if not item or item.status != DirectTransferStatus.PENDING_APPROVAL or as_utc(item.expires_at) < now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Transfer request is no longer pending")

    item.status = DirectTransferStatus.ACCEPTED
    item.updated_at = now
    item.expires_at = now + timedelta(minutes=60)
    db.commit()
    db.refresh(item)

    get_audit_logger().write(
        event="direct_transfer_accept",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        ip=get_client_ip(request),
        tool="direct_transfer",
        meta={"transfer_id": item.id},
    )
    return _to_out(db, item, current_user.id)


@router.post("/{transfer_id}/reject", response_model=DirectTransferOut, dependencies=[Depends(verify_csrf)])
def reject_direct_request(
    transfer_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DirectTransferOut:
    item = db.scalar(
        select(DirectTransfer).where(DirectTransfer.id == transfer_id, DirectTransfer.recipient_id == current_user.id)
    )
    if not item or item.status != DirectTransferStatus.PENDING_APPROVAL:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Transfer request cannot be rejected")

    item.status = DirectTransferStatus.REJECTED
    item.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(item)

    get_audit_logger().write(
        event="direct_transfer_reject",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        ip=get_client_ip(request),
        tool="direct_transfer",
        meta={"transfer_id": item.id},
    )
    return _to_out(db, item, current_user.id)


@router.post("/{transfer_id}/cancel", response_model=DirectTransferOut, dependencies=[Depends(verify_csrf)])
def cancel_direct_request(
    transfer_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DirectTransferOut:
    item = db.scalar(
        select(DirectTransfer).where(DirectTransfer.id == transfer_id, DirectTransfer.sender_id == current_user.id)
    )
    if not item or item.status not in _ACTIVE_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Transfer cannot be cancelled")

    if item.stored_filename:
        try:
            resolve_transfer_path(item.stored_filename).unlink(missing_ok=True)
        except Exception:
            pass
        item.stored_filename = None

    item.status = DirectTransferStatus.CANCELLED
    item.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(item)

    get_audit_logger().write(
        event="direct_transfer_cancel",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        ip=get_client_ip(request),
        tool="direct_transfer",
        meta={"transfer_id": item.id},
    )
    return _to_out(db, item, current_user.id)


@router.post("/{transfer_id}/upload", response_model=DirectTransferOut, dependencies=[Depends(verify_csrf)])
async def upload_direct_payload(
    transfer_id: str,
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DirectTransferOut:
    runtime = get_runtime_settings(db)
    item = db.scalar(
        select(DirectTransfer).where(DirectTransfer.id == transfer_id, DirectTransfer.sender_id == current_user.id)
    )
    now = datetime.now(UTC)
    if not item or item.status != DirectTransferStatus.ACCEPTED or as_utc(item.expires_at) < now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Recipient must accept transfer before upload")

    # Security (F-36/H3): Atomically claim ACCEPTED -> UPLOADING to prevent concurrent double-upload races.
    claim = db.execute(
        update(DirectTransfer)
        .where(
            DirectTransfer.id == transfer_id,
            DirectTransfer.sender_id == current_user.id,
            DirectTransfer.status == DirectTransferStatus.ACCEPTED,
        )
        .values(status=DirectTransferStatus.UPLOADING, updated_at=now)
    )
    db.commit()
    if claim.rowcount != 1:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Transfer upload already in progress or completed")
    db.refresh(item)

    stored_filename = f"direct_{uuid.uuid4().hex}.enc"
    dest_path = resolve_transfer_path(stored_filename)
    try:
        actual_bytes, sha256 = await encrypt_stream_to_file(
            _upload_chunks(file),
            dest_path,
            max_bytes=runtime.max_transfer_bytes,
        )
    except ValueError as exc:
        item.status = DirectTransferStatus.ACCEPTED
        item.updated_at = datetime.now(UTC)
        db.commit()
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)) from exc

    done_at = datetime.now(UTC)
    item.stored_filename = stored_filename
    item.declared_bytes = actual_bytes
    item.sha256 = sha256
    item.status = DirectTransferStatus.READY
    item.updated_at = done_at
    item.expires_at = done_at + timedelta(hours=2)
    db.commit()
    db.refresh(item)

    get_audit_logger().write(
        event="direct_transfer_upload",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        ip=get_client_ip(request),
        tool="direct_transfer",
        input_files=1,
        input_bytes=actual_bytes,
        meta={"transfer_id": item.id},
    )
    return _to_out(db, item, current_user.id)


@router.post("/{transfer_id}/download")
def download_direct_payload(
    transfer_id: str,
    request: Request,
    csrf_cookie: str | None = Cookie(default=None, alias="csrf_token"),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    csrf_form_token: str | None = Form(default=None, alias="csrf_token"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    # Security (F-20): Require double-submit CSRF token via X-CSRF-Token header or form field
    # so cross-site POST forms cannot silently burn a recipient's one-time direct transfer.
    submitted_csrf = x_csrf_token or csrf_form_token
    if not csrf_cookie or not submitted_csrf or not hmac.compare_digest(csrf_cookie, submitted_csrf):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token invalid or missing")

    item = db.scalar(
        select(DirectTransfer).where(DirectTransfer.id == transfer_id, DirectTransfer.recipient_id == current_user.id)
    )
    now = datetime.now(UTC)
    if not item or item.status != DirectTransferStatus.READY or not item.stored_filename or as_utc(item.expires_at) < now:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Direct transfer is not ready for download")

    enc_path = resolve_transfer_path(item.stored_filename)
    if not enc_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Encrypted relay payload missing")

    # Security (H3): Atomically claim READY -> COMPLETED so concurrent downloads cannot both stream.
    claim = db.execute(
        update(DirectTransfer)
        .where(
            DirectTransfer.id == item.id,
            DirectTransfer.recipient_id == current_user.id,
            DirectTransfer.status == DirectTransferStatus.READY,
        )
        .values(status=DirectTransferStatus.COMPLETED, updated_at=now)
    )
    db.commit()
    if claim.rowcount != 1:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Direct transfer is not ready for download")

    get_audit_logger().write(
        event="direct_transfer_download",
        status="success",
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role.value,
        ip=get_client_ip(request),
        tool="direct_transfer",
        output_bytes=item.declared_bytes,
        meta={"transfer_id": item.id, "burned": True},
    )

    def _stream_and_burn():
        try:
            yield from decrypt_file_stream(enc_path)
        finally:
            enc_path.unlink(missing_ok=True)

    return StreamingResponse(
        _stream_and_burn(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": content_disposition_header(item.display_name),
            "Content-Length": str(item.declared_bytes),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
        },
    )
