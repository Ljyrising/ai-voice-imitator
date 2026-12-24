"""RQ worker entry point. Usage: python -m app.worker"""
from __future__ import annotations

import logging
import sys

from .config import Settings
from .logging_config import configure_logging
from .services.generation_service import run_generation_job

logger = logging.getLogger(__name__)


def run_job(job_id: str) -> None:
    """RQ job function. Do not rename without updating RqTaskRunner.submit()."""
    settings = Settings()
    settings.ensure_dirs()
    logger.info("RQ worker picked up job %s", job_id)
    run_generation_job(job_id, settings)


def main() -> int:  # pragma: no cover - process entry
    from redis import Redis
    from rq import Queue, Worker

    settings = Settings()
    configure_logging(settings.log_level)
    settings.ensure_dirs()
    if not settings.redis_url:
        print("REDIS_URL is required for the RQ worker.", file=sys.stderr)
        return 2
    connection = Redis.from_url(settings.redis_url)
    queues = [Queue(settings.queue_name, connection=connection)]
    worker = Worker(queues, connection=connection)
    worker.work(with_scheduler=False)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
