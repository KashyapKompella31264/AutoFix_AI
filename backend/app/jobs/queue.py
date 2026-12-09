"""One bounded worker with deduplicated scheduling and cooperative shutdown."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from queue import Empty, Queue
from uuid import UUID

from app.db.repository import get_job, request_cancel
from app.domain.schemas import JobStatus
from app.sandbox.runner import stop_job_sandbox


class JobQueue:
    def __init__(self, worker_fn: Callable[[UUID | str], None] | None) -> None:
        if worker_fn is None:
            raise ValueError("Worker function required")
        self.worker_fn = worker_fn
        self.queue: Queue[UUID | str] = Queue(maxsize=100)
        self.running = False
        self.worker_thread: threading.Thread | None = None
        self.current_job: UUID | str | None = None
        self._pending: set[str] = set()
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self.worker_thread and self.worker_thread.is_alive():
                return
            self.running = True
            self.worker_thread = threading.Thread(
                target=self._run, name="autofix-worker", daemon=True
            )
            self.worker_thread.start()

    def stop(self) -> None:
        with self._lock:
            self.running = False
            active = self.current_job
        if active:
            request_cancel(active)

            with contextlib.suppress(Exception):
                stop_job_sandbox(active)
        while True:
            try:
                job_id = self.queue.get_nowait()
                request_cancel(job_id)
                with self._lock:
                    self._pending.discard(str(job_id))
                self.queue.task_done()
            except Empty:
                break
        if self.worker_thread:
            self.worker_thread.join(timeout=70)
            if self.worker_thread.is_alive():
                raise RuntimeError("Worker did not stop within its bounded shutdown period")

    def enqueue(self, job_id: UUID | str) -> bool:
        job = get_job(job_id)
        if not job or job.status != JobStatus.QUEUED:
            return False
        with self._lock:
            if not self.running or str(job_id) in self._pending or self.queue.full():
                return False
            self._pending.add(str(job_id))
            self.queue.put_nowait(job_id)
        return True

    def _run(self) -> None:
        while self.running:
            try:
                job_id = self.queue.get(timeout=0.2)
            except Empty:
                continue
            try:
                with self._lock:
                    self.current_job = job_id
                    running = self.running
                if running:
                    self.worker_fn(job_id)
                else:
                    request_cancel(job_id)
            except Exception as error:
                # Deferred SDK, platform or service import avoids eager cycles.
                from app.jobs.worker import fail_job  # noqa: PLC0415

                fail_job(job_id, error)
            finally:
                with self._lock:
                    self.current_job = None
                    self._pending.discard(str(job_id))
                self.queue.task_done()


_job_queue = None


def get_job_queue(worker_fn: Callable[[UUID | str], None] | None = None) -> JobQueue:
    # Module owns a single lazily initialized service instance.
    global _job_queue  # noqa: PLW0603
    if _job_queue is None:
        if worker_fn is None:
            # Deferred SDK, platform or service import avoids eager cycles.
            from app.jobs.worker import run_job_worker  # noqa: PLC0415

            worker_fn = run_job_worker
        _job_queue = JobQueue(worker_fn)
    return _job_queue
