"""FastAPI dependencies bound to app.state (created by create_app/lifespan)."""
from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from ..config import Settings
from ..services.task_runner import TaskRunner


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    db: Session = factory()
    try:
        yield db
    finally:
        db.close()


def get_runner(request: Request) -> TaskRunner:
    return request.app.state.task_runner
