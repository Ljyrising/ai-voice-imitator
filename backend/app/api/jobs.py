"""Generation job endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from ..schemas import JobOut
from ..services import job_service
from ..services.presenters import job_out
from ..services.task_runner import TaskRunner
from .deps import get_db, get_runner, get_settings

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobOut, summary="查询生成任务状态与进度")
def get_job(job_id: str, db: Session = Depends(get_db)):
    return job_out(job_service.get_job(db, job_id))


@router.post("/{job_id}/cancel", response_model=JobOut, summary="取消生成任务")
def cancel_job(
    job_id: str,
    db: Session = Depends(get_db),
    runner: TaskRunner = Depends(get_runner),
):
    return job_out(job_service.cancel_job(db, runner, job_id))


@router.post("/{job_id}/retry", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED, summary="重试失败或已取消的任务")
def retry_job(
    job_id: str,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
    runner: TaskRunner = Depends(get_runner),
):
    return job_out(job_service.retry_job(db, settings, runner, job_id))
