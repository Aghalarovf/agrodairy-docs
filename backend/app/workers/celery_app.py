from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "agrodairy_utils",
    broker=settings.valkey_url,
    backend=settings.valkey_url,
    include=["app.workers.pdf_tasks", "app.workers.cleanup_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Keep excess jobs queued in Valkey rather than prefetched in worker memory.
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Security (F-14): Prevent pathological PDF/OCR jobs from pinning worker slots forever.
    task_soft_time_limit=240,
    task_time_limit=300,
    worker_concurrency=settings.max_global_concurrency,
    broker_connection_retry_on_startup=True,
    result_expires=3600,
    beat_schedule={
        "ephemeral-file-purge": {
            "task": "app.workers.cleanup_tasks.run_ephemeral_cleanup",
            "schedule": 120.0,
        },
        "daily-retention-cleanup": {
            "task": "app.workers.cleanup_tasks.run_retention_cleanup",
            "schedule": crontab(hour=2, minute=30),
        },
    },
)
