from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.runtime_config import get_runtime_settings
from app.models.job import Job, JobStatus
from app.models.user import User
from app.schemas.job import JobOut
from app.workers.dispatcher import get_job_queue_position, get_system_concurrency_snapshot

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobOut)
def get_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JobOut:
    job = db.scalar(select(Job).where(Job.id == job_id, Job.owner_id == current_user.id))
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    runtime = get_runtime_settings(db)
    active, _ = get_system_concurrency_snapshot()
    qpos = get_job_queue_position(job.id) if job.status == JobStatus.QUEUED else None

    return JobOut(
        id=job.id,
        tool=job.tool,
        status=job.status,
        queue_position=qpos,
        active_global_jobs=active,
        max_global_concurrency=runtime.max_global_concurrency,
        input_file_count=job.input_file_count,
        input_total_bytes=job.input_total_bytes,
        output_document_id=job.output_document_id,
        error_message=job.error_message,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )
