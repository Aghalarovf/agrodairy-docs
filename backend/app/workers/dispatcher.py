from typing import Any

from app.core.config import get_settings
from app.workers.concurrency import (
    enqueue_job_order,
    get_concurrency_snapshot,
    get_queue_position,
)
from app.workers.local_queue import local_queue


def dispatch_pdf_job(
    *,
    job_id: str,
    user_id: str,
    tool: str,
    input_paths: list[str],
    output_display_name: str,
    params: dict[str, Any],
) -> int:
    if get_settings().queue_backend == "local":
        return local_queue.enqueue(
            job_id=job_id,
            user_id=user_id,
            tool=tool,
            input_paths=input_paths,
            output_display_name=output_display_name,
            params=params,
        )

    from app.workers.pdf_tasks import process_pdf_job

    queue_pos = enqueue_job_order(job_id)
    process_pdf_job.delay(
        job_id,
        user_id,
        tool,
        input_paths,
        output_display_name,
        params,
    )
    return queue_pos


def get_job_queue_position(job_id: str) -> int | None:
    if get_settings().queue_backend == "local":
        return local_queue.get_queue_position(job_id)
    return get_queue_position(job_id)


def get_system_concurrency_snapshot() -> tuple[int, int]:
    if get_settings().queue_backend == "local":
        return local_queue.get_snapshot()
    return get_concurrency_snapshot()
