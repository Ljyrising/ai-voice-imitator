"""Background task runners: in-process threads for local/test, RQ + Redis for Docker/production."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Protocol

from ..config import Settings
from ..errors import AppError

logger = logging.getLogger(__name__)


class TaskRunner(Protocol):
    backend: str

    def submit(self, job_id: str) -> str | None: ...

    def cancel(self, job_id: str, external_id: str | None = None) -> bool: ...

    def shutdown(self) -> None: ...


def _inline_entry(job_id: str, settings: Settings) -> None:
    from .generation_service import run_generation_job

    try:
        run_generation_job(job_id, settings)
    except Exception:  # noqa: BLE001
        logger.exception("Inline task crashed for job %s", job_id)


class InlineTaskRunner:
    """ThreadPoolExecutor-based async execution. Keeps API requests non-blocking without Redis."""

    backend = "inline"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, settings.inline_workers), thread_name_prefix="tts-worker"
        )
        self._futures: dict[str, Future] = {}
        self._lock = threading.Lock()
        self._closed = False

    def submit(self, job_id: str) -> str | None:
        if self._closed:
            raise AppError(503, "queue_unavailable", "任务执行器已关闭，请重启服务。")
        with self._lock:
            future = self._executor.submit(_inline_entry, job_id, self.settings)
            self._futures[job_id] = future
            future.add_done_callback(lambda _f, jid=job_id: self._forget(jid))
        return None

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._futures.pop(job_id, None)

    def cancel(self, job_id: str, external_id: str | None = None) -> bool:
        """Returns True only when the queued future was cancelled before starting."""
        with self._lock:
            future = self._futures.get(job_id)
            if future is not None and future.cancel():
                self._futures.pop(job_id, None)
                return True
        return False

    def shutdown(self) -> None:
        self._closed = True
        # Do not wait for long-running jobs on dev reload/shutdown; workers finish in background.
        self._executor.shutdown(wait=False, cancel_futures=False)


class RqTaskRunner:
    backend = "rq"

    def __init__(self, settings: Settings) -> None:
        if not settings.redis_url:
            raise AppError(503, "redis_not_configured", "TASK_BACKEND=rq 时必须配置 REDIS_URL。")
        try:
            import redis
            from rq import Queue
        except Exception as exc:  # noqa: BLE001
            raise AppError(503, "rq_missing", "未安装 RQ/redis 依赖，无法使用 RQ 任务队列。") from exc
        self.settings = settings
        self._redis = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=5)
        self._queue = Queue(settings.queue_name, connection=self._redis)
        self._redis_module = redis

    def submit(self, job_id: str) -> str | None:
        try:
            job = self._queue.enqueue(
                "app.worker.run_job",
                job_id,
                job_timeout=3600,
                result_ttl=600,
                failure_ttl=3600,
            )
            return job.id
        except Exception as exc:  # noqa: BLE001
            logger.exception("Failed to enqueue job %s to Redis", job_id)
            raise AppError(
                503,
                "queue_unavailable",
                "无法连接任务队列 Redis，请确认 Redis 与 worker 服务已启动。",
            ) from exc

    def cancel(self, job_id: str, external_id: str | None = None) -> bool:
        if not external_id:
            return False
        try:
            from rq.job import Job

            job = Job.fetch(external_id, connection=self._redis)
            job.cancel()
            return True
        except Exception:  # noqa: BLE001
            return False

    def shutdown(self) -> None:
        try:
            self._redis.close()
        except Exception:  # noqa: BLE001
            pass


def build_task_runner(settings: Settings) -> TaskRunner:
    if settings.task_backend == "rq":
        return RqTaskRunner(settings)
    return InlineTaskRunner(settings)
