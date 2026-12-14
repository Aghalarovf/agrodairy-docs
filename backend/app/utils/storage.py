from datetime import UTC, datetime, timedelta
import hashlib
from pathlib import Path
import shutil
import uuid

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.runtime_config import get_runtime_settings
from app.models.document import Document

_CHUNK_SIZE = 1024 * 1024


def ensure_storage_dirs() -> None:
    settings = get_settings()
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    settings.documents_dir.mkdir(parents=True, exist_ok=True)
    settings.transfers_dir.mkdir(parents=True, exist_ok=True)
    settings.logs_dir.mkdir(parents=True, exist_ok=True)


def create_job_workdir(job_id: str) -> Path:
    ensure_storage_dirs()
    base = get_settings().uploads_dir.resolve()
    workdir = (base / job_id).resolve()
    if not workdir.is_relative_to(base):
        raise ValueError("Invalid job directory")
    workdir.mkdir(parents=True, exist_ok=True)
    return workdir


def cleanup_job_workdir(job_id: str) -> None:
    base = get_settings().uploads_dir.resolve()
    workdir = (base / job_id).resolve()
    if workdir.is_relative_to(base) and workdir.exists():
        shutil.rmtree(workdir, ignore_errors=True)


def user_documents_dir(user_id: str) -> Path:
    ensure_storage_dirs()
    base = get_settings().documents_dir.resolve()
    target = (base / user_id).resolve()
    if not target.is_relative_to(base):
        raise ValueError("Invalid user directory")
    target.mkdir(parents=True, exist_ok=True)
    return target


def resolve_user_document_path(user_id: str, stored_filename: str) -> Path:
    user_dir = user_documents_dir(user_id).resolve()
    candidate = (user_dir / stored_filename).resolve()
    if not candidate.is_relative_to(user_dir):
        raise ValueError("Path traversal blocked")
    return candidate


def resolve_transfer_path(stored_filename: str) -> Path:
    ensure_storage_dirs()
    base = get_settings().transfers_dir.resolve()
    candidate = (base / stored_filename).resolve()
    if not candidate.is_relative_to(base):
        raise ValueError("Path traversal blocked")
    return candidate


async def save_upload_streaming(
    upload: UploadFile,
    dest_dir: Path,
    extension: str,
    max_file_bytes: int,
) -> tuple[Path, int]:
    dest = (dest_dir / f"{uuid.uuid4().hex}{extension}").resolve()
    if not dest.is_relative_to(dest_dir.resolve()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid file destination")

    total = 0
    try:
        with dest.open("wb") as fh:
            while chunk := await upload.read(_CHUNK_SIZE):
                total += len(chunk)
                if total > max_file_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"File exceeds maximum allowed size ({max_file_bytes // (1024 * 1024)} MB)",
                    )
                fh.write(chunk)
    except Exception:
        dest.unlink(missing_ok=True)
        raise

    if total == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty file uploaded")
    return dest, total


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def enforce_user_quota(db: Session, user_id: str, keep_document_id: str | None = None) -> None:
    runtime = get_runtime_settings(db)
    docs = list(
        db.scalars(
            select(Document)
            .where(Document.owner_id == user_id)
            .order_by(Document.created_at.asc())
        )
    )
    while docs and len(docs) > runtime.user_max_documents:
        oldest = docs.pop(0)
        if keep_document_id and oldest.id == keep_document_id:
            continue
        try:
            path = resolve_user_document_path(user_id, oldest.stored_filename)
            path.unlink(missing_ok=True)
        except Exception:
            pass
        db.delete(oldest)

    # Also enforce total byte storage quota across remaining stored files
    while docs and get_user_storage_bytes(db, user_id) > runtime.user_max_storage_bytes:
        oldest = docs.pop(0)
        if keep_document_id and oldest.id == keep_document_id:
            continue
        try:
            path = resolve_user_document_path(user_id, oldest.stored_filename)
            if not path.exists():
                continue
            path.unlink(missing_ok=True)
        except Exception:
            pass
        db.delete(oldest)
    db.commit()


def store_output_document(
    db: Session,
    *,
    user_id: str,
    job_id: str,
    tool: str,
    source_path: Path,
    display_name: str,
    mime_type: str,
    page_count: int | None,
    save_to_storage: bool = False,
) -> Document:
    runtime = get_runtime_settings(db)
    ext = source_path.suffix.lower() or ".pdf"
    stored_filename = f"{uuid.uuid4().hex}{ext}"
    dest = resolve_user_document_path(user_id, stored_filename)
    shutil.move(str(source_path), str(dest))

    size_bytes = dest.stat().st_size
    sha256 = compute_sha256(dest)
    now = datetime.now(UTC)

    doc = Document(
        owner_id=user_id,
        job_id=job_id,
        tool=tool,
        display_name=display_name,
        stored_filename=stored_filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        page_count=page_count,
        sha256=sha256,
        save_to_storage=save_to_storage,
        created_at=now,
        expires_at=now + timedelta(days=runtime.user_doc_retention_days),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    enforce_user_quota(db, user_id, keep_document_id=doc.id)
    return doc


def get_user_storage_bytes(db: Session, user_id: str) -> int:
    saved_docs = list(
        db.scalars(
            select(Document).where(
                Document.owner_id == user_id,
                Document.save_to_storage.is_(True),
            )
        )
    )
    total = 0
    for doc in saved_docs:
        try:
            path = resolve_user_document_path(user_id, doc.stored_filename)
            if path.is_file():
                total += path.stat().st_size
        except Exception:
            pass
    return total
