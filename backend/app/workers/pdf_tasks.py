from datetime import UTC, datetime
from pathlib import Path
import time
from typing import Any

from app.core.audit_logger import get_audit_logger
from app.core.crypto import decrypt_ephemeral_secret
from app.core.database import SessionLocal
from app.models.job import Job, JobStatus
from app.models.user import User
from app.services.pdf.images import images_to_pdf, pdf_to_images
from app.services.pdf.merge import merge_pdfs
from app.services.pdf.ocr import run_ocr
from app.services.pdf.office import office_to_pdf
from app.services.pdf.organize import organize_pdf
from app.services.pdf.protect import protect_pdf, unlock_pdf
from app.services.pdf.sanitizer import sanitize_file_metadata
from app.services.pdf.split import split_pdf
from app.utils.storage import cleanup_job_workdir, store_output_document
from app.workers.celery_app import celery_app
from app.workers.concurrency import (
    release_slot,
    remove_from_queue_order,
    try_acquire_slot,
)


def execute_pdf_job(
    *,
    job_id: str,
    user_id: str,
    tool: str,
    input_paths: list[str],
    output_display_name: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    started_monotonic = time.monotonic()
    db = SessionLocal()
    audit = get_audit_logger()
    user: User | None = None
    job: Job | None = None

    try:
        job = db.get(Job, job_id)
        user = db.get(User, user_id)
        if not job or not user:
            return {"status": "missing"}

        job.status = JobStatus.PROCESSING
        job.started_at = datetime.now(UTC)
        db.commit()

        paths = [Path(p) for p in input_paths]
        workdir = paths[0].parent
        raw_output = workdir / f"output_{job_id}.pdf"
        mime_type = "application/pdf"
        page_count: int | None = None

        if tool == "merge":
            page_count = merge_pdfs(paths, raw_output, page_plan=params.get("page_plan"))
        elif tool == "split":
            raw_output, mime_type, page_count = split_pdf(
                paths[0],
                raw_output,
                mode=str(params.get("mode", "range")),
                ranges=params.get("ranges"),
            )
            if mime_type == "application/zip" and not output_display_name.lower().endswith(".zip"):
                output_display_name = Path(output_display_name).stem + ".zip"
        elif tool == "organize":
            raw_img_map = params.get("image_map") or {}
            page_count = organize_pdf(
                paths[0],
                raw_output,
                params.get("operations", []),
                global_options=params.get("global_options"),
                image_map={str(k): Path(v) for k, v in raw_img_map.items()},
            )
        elif tool == "images_to_pdf":
            page_count = images_to_pdf(paths, raw_output)
        elif tool == "pdf_to_images":
            raw_output, mime_type, page_count = pdf_to_images(
                paths[0],
                raw_output,
                image_format=str(params.get("image_format", "png")),
                dpi=int(params.get("dpi", 150)),
            )
            if not output_display_name.lower().endswith(".zip"):
                output_display_name = Path(output_display_name).stem + ".zip"
        elif tool == "protect":
            raw_owner = params.get("owner_password")
            page_count = protect_pdf(
                paths[0],
                raw_output,
                user_password=decrypt_ephemeral_secret(str(params.get("user_password", "")), b"pdf-protect-user"),
                owner_password=decrypt_ephemeral_secret(str(raw_owner), b"pdf-protect-owner") if raw_owner else None,
                allow_print=bool(params.get("allow_print", True)),
                allow_copy=bool(params.get("allow_copy", False)),
            )
        elif tool == "unlock":
            page_count = unlock_pdf(
                paths[0],
                raw_output,
                password=decrypt_ephemeral_secret(str(params.get("password", "")), b"pdf-unlock"),
            )
        elif tool == "office_to_pdf":
            page_count = office_to_pdf(paths[0], raw_output)
        elif tool == "ocr":
            raw_output, mime_type, page_count = run_ocr(
                paths[0],
                raw_output,
                lang=str(params.get("lang", "aze+eng+rus")),
                output_mode=str(params.get("output_mode", "pdf")),
                dpi=int(params.get("dpi", 200)),
            )
            if mime_type.startswith("text/plain") and not output_display_name.lower().endswith(".txt"):
                output_display_name = Path(output_display_name).stem + ".txt"
        elif tool == "sanitize":
            raw_output, mime_type, page_count = sanitize_file_metadata(
                paths[0],
                raw_output,
                strip_annotations=bool(params.get("strip_annotations", True)),
            )
            if not output_display_name.lower().endswith(raw_output.suffix.lower()):
                output_display_name = Path(output_display_name).stem + raw_output.suffix.lower()
        else:
            raise ValueError(f"Unsupported tool: {tool}")

        save_to_storage = bool(params.get("save_to_storage", False))
        doc = store_output_document(
            db,
            user_id=user.id,
            job_id=job.id,
            tool=tool,
            source_path=raw_output,
            display_name=output_display_name,
            mime_type=mime_type,
            page_count=page_count,
            save_to_storage=save_to_storage,
        )

        job.status = JobStatus.COMPLETED
        job.output_document_id = doc.id
        job.completed_at = datetime.now(UTC)
        db.commit()

        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        audit.write(
            event="pdf_process",
            status="success",
            user_id=user.id,
            username=user.username,
            role=user.role.value,
            auth_source=user.auth_source.value,
            ip=job.client_ip,
            tool=tool,
            job_id=job.id,
            input_files=job.input_file_count,
            input_bytes=job.input_total_bytes,
            output_bytes=doc.size_bytes,
            duration_ms=duration_ms,
            meta={"document_id": doc.id, "page_count": page_count, "save_to_storage": save_to_storage},
        )
        return {"status": "completed", "document_id": doc.id}

    except Exception as exc:
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        raw_err = str(exc)[:300]
        # F-28: Return safe validation errors to user; keep internal/filesystem traces in audit logs only.
        if isinstance(exc, ValueError) and not any(tok in raw_err for tok in ("/app/", "\\", "Traceback")):
            public_err = raw_err
        else:
            public_err = "Document processing failed. Please verify the file and try again."
        db.rollback()
        job = db.get(Job, job_id)
        if job:
            job.status = JobStatus.FAILED
            job.error_message = public_err
            job.completed_at = datetime.now(UTC)
            db.commit()
        audit.write(
            event="pdf_process",
            status="failed",
            user_id=user.id if user else user_id,
            username=user.username if user else None,
            role=user.role.value if user else None,
            auth_source=user.auth_source.value if user else None,
            ip=job.client_ip if job else None,
            tool=tool,
            job_id=job_id,
            input_files=job.input_file_count if job else len(input_paths),
            input_bytes=job.input_total_bytes if job else None,
            duration_ms=duration_ms,
            error=raw_err,
        )
        return {"status": "failed", "error": public_err}
    finally:
        cleanup_job_workdir(job_id)
        db.close()


@celery_app.task(bind=True, name="app.workers.pdf_tasks.process_pdf_job")
def process_pdf_job(
    self,
    job_id: str,
    user_id: str,
    tool: str,
    input_paths: list[str],
    output_display_name: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    acquired = try_acquire_slot(job_id, user_id, tool=tool)
    if acquired <= 0:
        # Security (F-14): Bound slot-acquisition retries so deadlocks cannot loop forever.
        if self.request.retries >= 30:
            db = SessionLocal()
            try:
                job = db.get(Job, job_id)
                if job and job.status == JobStatus.QUEUED:
                    job.status = JobStatus.FAILED
                    job.error_message = "Worker capacity timeout; please retry."
                    job.completed_at = datetime.now(UTC)
                    db.commit()
            finally:
                remove_from_queue_order(job_id)
                cleanup_job_workdir(job_id)
                db.close()
            return {"status": "failed", "error": "Worker capacity timeout"}
        raise self.retry(countdown=2, max_retries=30)

    remove_from_queue_order(job_id)
    try:
        return execute_pdf_job(
            job_id=job_id,
            user_id=user_id,
            tool=tool,
            input_paths=input_paths,
            output_display_name=output_display_name,
            params=params,
        )
    finally:
        release_slot(job_id, user_id)
