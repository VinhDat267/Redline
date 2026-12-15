from __future__ import annotations

from collections.abc import Callable
import logging
from threading import Event, Thread

from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.services import ai_batch_jobs as ai_batch_job_service
from app.services import ai_task_jobs as ai_task_job_service


logger = logging.getLogger(__name__)


class AIBatchWorker:
    def __init__(
        self,
        session_factory: sessionmaker,
        *,
        concurrency: int,
        poll_interval_seconds: float,
        process_next_job: Callable[..., bool] | None = None,
        process_next_task_job: Callable[[sessionmaker], bool] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._concurrency = max(1, concurrency)
        self._poll_interval_seconds = poll_interval_seconds
        self._process_next_job = process_next_job or ai_batch_job_service.process_next_ai_batch_job
        if process_next_task_job is not None:
            self._process_next_task_job: Callable[[sessionmaker], bool] | None = process_next_task_job
        elif process_next_job is None:
            self._process_next_task_job = ai_task_job_service.process_next_ai_task_job
        else:
            self._process_next_task_job = None
        self._stop_event = Event()
        self._wake_event = Event()
        self._task_wake_event = Event()
        self._thread: Thread | None = None
        self._task_threads: list[Thread] = []

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._run_batch_loop, name="redline-ai-batch-worker", daemon=True)
        self._thread.start()

        self._task_threads = []
        if self._process_next_task_job is not None:
            task_worker_count = 1 if settings.is_sqlite else min(self._concurrency, 4)
            for idx in range(task_worker_count):
                task_thread = Thread(
                    target=self._run_task_loop,
                    name=f"redline-ai-task-worker-{idx + 1}",
                    daemon=True,
                )
                task_thread.start()
                self._task_threads.append(task_thread)

        self.wake()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        self._task_wake_event.set()
        join_timeout = max(1.0, self._poll_interval_seconds + 1.0)
        if self._thread is not None:
            self._thread.join(timeout=join_timeout)
        self._thread = None
        for task_thread in self._task_threads:
            task_thread.join(timeout=join_timeout)
        self._task_threads = []

    def wake(self) -> None:
        self._wake_event.set()
        self._task_wake_event.set()

    def _run_batch_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.wait(timeout=self._poll_interval_seconds)
            self._wake_event.clear()

            if self._stop_event.is_set():
                return

            while not self._stop_event.is_set():
                try:
                    processed = self._process_next_job(
                        self._session_factory,
                        concurrency=self._concurrency,
                    )
                except Exception:
                    logger.exception("AI batch worker iteration failed.")
                    processed = False

                if not processed:
                    break

    def _run_task_loop(self) -> None:
        if self._process_next_task_job is None:
            return
        while not self._stop_event.is_set():
            self._task_wake_event.wait(timeout=self._poll_interval_seconds)
            self._task_wake_event.clear()

            if self._stop_event.is_set():
                return

            while not self._stop_event.is_set():
                try:
                    processed = self._process_next_task_job(self._session_factory)
                except Exception:
                    logger.exception("AI task worker iteration failed.")
                    processed = False

                if not processed:
                    break
