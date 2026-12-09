from datetime import datetime

from pydantic import BaseModel

from app.models.job import JobStatus


class JobOut(BaseModel):
    id: str
    tool: str
    status: JobStatus
    queue_position: int | None = None
    active_global_jobs: int | None = None
    max_global_concurrency: int | None = None
    input_file_count: int
    input_total_bytes: int
    output_document_id: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}
