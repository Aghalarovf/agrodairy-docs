from collections import deque
from dataclasses import dataclass
import threading
import time
from typing import Any

from app.core.runtime_config import get_runtime_settings
from app.workers.concurrency import HEAVY_TOOLS


@dataclass
class _QueuedTask:
    job_id: str
    user_id: str
    tool: str
    input_paths: list[str]
    output_display_name: str
    params: dict[str, Any]


class LocalConcurrencyQueue:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_global: set[str] = set()
        self._active_per_user: dict[str, set[str]] = {}
        self._active_heavy: set[str] = set()
        self._active_heavy_per_user: dict[str, set[str]] = {}
        self._pending: deque[_QueuedTask] = deque()
        self._cleanup_stop = threading.Event()
        self._cleanup_thread: threading.Thread | None = None

    def enqueue(
        self,
        *,
        job_id: str,
        user_id: str,
        tool: str,
        input_paths: list[str],
        output_display_name: str,
        params: dict[str, Any],
    ) -> int:
        task = _QueuedTask(
            job_id=job_id,
            user_id=user_id,
            tool=tool,
            input_paths=input_paths,
            output_display_name=output_display_name,
            params=params,
        )
        with self._lock:
            self._pending.append(task)
            pos = len(self._pending)
            self._drain_locked()
            return pos

    def get_queue_position(self, job_id: str) -> int | None:
        with self._lock:
            for idx, item in enumerate(self._pending, start=1):
                if item.job_id == job_id:
                    return idx
            return None

    def get_snapshot(self) -> tuple[int, int]:
        with self._lock:
            return len(self._active_global), len(self._pending)

    def trigger_drain(self) -> None:
        with self._lock:
            self._drain_locked()

    def _drain_locked(self) -> None:
        runtime = get_runtime_settings()
        scanned = 0
        while self._pending and len(self._active_global) < runtime.max_global_concurrency and scanned < len(self._pending):
            candidate = self._pending[0]
            user_active = self._active_per_user.get(candidate.user_id, set())
            if len(user_active) >= runtime.max_user_concurrency:
                self._pending.rotate(-1)
                scanned += 1
                continue

            is_heavy = candidate.tool in HEAVY_TOOLS
            if is_heavy:
                heavy_user_active = self._active_heavy_per_user.get(candidate.user_id, set())
                if (
                    len(self._active_heavy) >= runtime.max_heavy_concurrency
                    or len(heavy_user_active) >= runtime.max_heavy_user_concurrency
                ):
                    self._pending.rotate(-1)
                    scanned += 1
                    continue

            self._pending.popleft()
            self._active_global.add(candidate.job_id)
            self._active_per_user.setdefault(candidate.user_id, set()).add(candidate.job_id)
            if is_heavy:
                self._active_heavy.add(candidate.job_id)
                self._active_heavy_per_user.setdefault(candidate.user_id, set()).add(candidate.job_id)
            t = threading.Thread(target=self._run_task, args=(candidate,), daemon=True)
            t.start()
            scanned = 0

    def _run_task(self, task: _QueuedTask) -> None:
        from app.workers.pdf_tasks import execute_pdf_job

        try:
            execute_pdf_job(
                job_id=task.job_id,
                user_id=task.user_id,
                tool=task.tool,
                input_paths=task.input_paths,
                output_display_name=task.output_display_name,
                params=task.params,
            )
        finally:
            with self._lock:
                self._active_global.discard(task.job_id)
                user_set = self._active_per_user.get(task.user_id)
                if user_set:
                    user_set.discard(task.job_id)
                    if not user_set:
                        self._active_per_user.pop(task.user_id, None)
                self._active_heavy.discard(task.job_id)
                heavy_user_set = self._active_heavy_per_user.get(task.user_id)
                if heavy_user_set:
                    heavy_user_set.discard(task.job_id)
                    if not heavy_user_set:
                        self._active_heavy_per_user.pop(task.user_id, None)
                self._drain_locked()

    def start_retention_scheduler(self) -> None:
        if self._cleanup_thread and self._cleanup_thread.is_alive():
            return
        self._cleanup_stop.clear()

        def _loop() -> None:
            from app.workers.cleanup_tasks import execute_retention_cleanup, purge_ephemeral_document_files

            last_full_cleanup = 0.0
            while not self._cleanup_stop.is_set():
                now_mono = time.monotonic()
                try:
                    if now_mono - last_full_cleanup >= 6 * 3600:
                        execute_retention_cleanup()
                        last_full_cleanup = now_mono
                    else:
                        purge_ephemeral_document_files()
                except Exception:
                    pass
                self._cleanup_stop.wait(timeout=120)

        self._cleanup_thread = threading.Thread(target=_loop, daemon=True, name="local-retention-cleanup")
        self._cleanup_thread.start()

    def stop_retention_scheduler(self) -> None:
        self._cleanup_stop.set()


local_queue = LocalConcurrencyQueue()
