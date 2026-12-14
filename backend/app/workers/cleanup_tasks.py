from datetime import UTC, datetime
import shutil
import time

from sqlalchemy import delete, or_, select

from app.core.audit_logger import get_audit_logger
from app.core.config import get_settings
from app.core.database import SessionLocal, as_utc
from app.models.direct_transfer import DirectTransfer, DirectTransferStatus
from app.models.document import Document
from app.models.token import RefreshToken
from app.models.transfer import FileTransfer
from app.utils.storage import resolve_transfer_path, resolve_user_document_path
from app.workers.celery_app import celery_app


_EPHEMERAL_DOC_TTL_SECONDS = 300  # 5 minutes for preview/download before binary purge
_EDITOR_SESSION_TTL_SECONDS = 900  # 15 minutes
_STALE_JOB_DIR_TTL_SECONDS = 600   # 10 minutes


def purge_ephemeral_document_files(max_age_seconds: int = _EPHEMERAL_DOC_TTL_SECONDS) -> int:
    """Delete ephemeral processed output file binaries older than max_age_seconds while preserving saved files and DB metadata."""
    removed_files = 0
    now_ts = time.time()
    cutoff = now_ts - max_age_seconds

    protected_paths = set()
    now_dt = datetime.now(UTC)
    db = SessionLocal()
    try:
        saved_docs = list(
            db.scalars(
                select(Document).where(
                    Document.save_to_storage.is_(True),
                    Document.expires_at >= now_dt,
                )
            )
        )
        for doc in saved_docs:
            try:
                protected_paths.add(resolve_user_document_path(doc.owner_id, doc.stored_filename).resolve())
            except Exception:
                pass
    finally:
        db.close()

    docs_dir = get_settings().documents_dir
    if docs_dir.exists():
        for item in docs_dir.rglob("*"):
            try:
                if item.is_file() and item.stat().st_mtime < cutoff:
                    if item.resolve() in protected_paths:
                        continue
                    item.unlink(missing_ok=True)
                    removed_files += 1
            except Exception:
                pass

    uploads_dir = get_settings().uploads_dir
    if uploads_dir.exists():
        editor_cutoff = now_ts - _EDITOR_SESSION_TTL_SECONDS
        job_cutoff = now_ts - _STALE_JOB_DIR_TTL_SECONDS
        for item in uploads_dir.iterdir():
            try:
                if not item.is_dir():
                    continue
                dir_cutoff = editor_cutoff if item.name.startswith("editor_") else job_cutoff
                if item.stat().st_mtime < dir_cutoff:
                    shutil.rmtree(item, ignore_errors=True)
            except Exception:
                pass

    return removed_files


def execute_retention_cleanup() -> dict[str, int]:
    now = datetime.now(UTC)
    audit = get_audit_logger()
    removed_logs = audit.purge_expired()
    removed_docs = 0
    removed_transfers = 0

    db = SessionLocal()
    try:
        expired_docs = list(db.scalars(select(Document).where(Document.expires_at < now)))
        for doc in expired_docs:
            try:
                resolve_user_document_path(doc.owner_id, doc.stored_filename).unlink(missing_ok=True)
            except Exception:
                pass
            db.delete(doc)
            removed_docs += 1

        expired_transfers = list(
            db.scalars(
                select(FileTransfer).where(
                    or_(FileTransfer.expires_at < now, FileTransfer.is_revoked.is_(True))
                )
            )
        )
        for tr in expired_transfers:
            try:
                resolve_transfer_path(tr.stored_filename).unlink(missing_ok=True)
            except Exception:
                pass
            if as_utc(tr.expires_at) < now:
                db.delete(tr)
                removed_transfers += 1

        stale_direct = list(
            db.scalars(
                select(DirectTransfer).where(
                    DirectTransfer.expires_at < now,
                    DirectTransfer.stored_filename.is_not(None),
                )
            )
        )
        for dt in stale_direct:
            try:
                resolve_transfer_path(dt.stored_filename).unlink(missing_ok=True)
            except Exception:
                pass
            dt.stored_filename = None
            if dt.status not in (
                DirectTransferStatus.COMPLETED,
                DirectTransferStatus.REJECTED,
                DirectTransferStatus.CANCELLED,
            ):
                dt.status = DirectTransferStatus.EXPIRED
            removed_transfers += 1

        db.execute(delete(RefreshToken).where(RefreshToken.expires_at < now))
        db.commit()
    finally:
        db.close()

    purged_ephemeral = purge_ephemeral_document_files()

    audit.write(
        event="retention_cleanup",
        status="success",
        meta={
            "removed_logs": removed_logs,
            "removed_documents": removed_docs,
            "removed_transfers": removed_transfers,
            "purged_ephemeral_files": purged_ephemeral,
        },
    )
    return {
        "removed_logs": removed_logs,
        "removed_documents": removed_docs,
        "removed_transfers": removed_transfers,
        "purged_ephemeral_files": purged_ephemeral,
    }


@celery_app.task(name="app.workers.cleanup_tasks.run_ephemeral_cleanup")
def run_ephemeral_cleanup() -> dict[str, int]:
    return {"purged_ephemeral_files": purge_ephemeral_document_files()}


@celery_app.task(name="app.workers.cleanup_tasks.run_retention_cleanup")
def run_retention_cleanup() -> dict[str, int]:
    return execute_retention_cleanup()
