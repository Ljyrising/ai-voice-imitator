"""Generation job lifecycle helpers: create, dispatch, cancel, retry."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .. import constants as C
from ..config import Settings
from ..errors import AppError, ConflictError, NotFoundError, ValidationAppError
from ..models import DialogueSegment, GenerationJob, Project
from ..schemas import GenerateRequest
from .project_service import get_project
from .task_runner import TaskRunner

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_job(db: Session, job_id: str) -> GenerationJob:
    job = db.get(GenerationJob, job_id)
    if job is None:
        raise NotFoundError("生成任务不存在", "job_not_found")
    return job


def _active_job(db: Session, project_id: str) -> GenerationJob | None:
    return db.query(GenerationJob).filter(
        GenerationJob.project_id == project_id, GenerationJob.status.in_(list(C.ACTIVE_JOB_STATUSES))
    ).order_by(GenerationJob.created_at.desc()).first()


def _segments_for_project(db: Session, project_id: str) -> list[DialogueSegment]:
    return list(
        db.query(DialogueSegment)
        .filter(DialogueSegment.project_id == project_id)
        .order_by(DialogueSegment.sort_order, DialogueSegment.created_at)
        .all()
    )


def _dispatch(db: Session, runner: TaskRunner, job: GenerationJob, settings: Settings) -> GenerationJob:
    try:
        external_id = runner.submit(job.id)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not dispatch job %s", job.id)
        message = exc.message if isinstance(exc, AppError) else "无法将任务加入执行队列，请检查 Redis / worker 服务。"
        job.status = C.JOB_FAILED
        job.current_step = "失败"
        job.error_message = message
        job.finished_at = _now()
        for seg in db.query(DialogueSegment).filter(DialogueSegment.id.in_(job.target_segment_ids or [])).all():
            if seg.status in C.ACTIVE_SEGMENT_STATUSES:
                seg.status = C.SEGMENT_FAILED
                seg.error_message = message
        db.commit()
        if isinstance(exc, AppError):
            raise exc
        raise AppError(503, "queue_unavailable", message) from exc
    if external_id:
        # Worker may already be running in another process; only update the external id.
        job.rq_job_id = external_id
        db.commit()
    db.refresh(job)
    return job


def create_project_job(
    db: Session, settings: Settings, runner: TaskRunner, project_id: str, payload: GenerateRequest
) -> GenerationJob:
    project = get_project(db, project_id)
    active = _active_job(db, project.id)
    if active is not None:
        raise ConflictError("当前项目已有生成任务在运行，请等待完成或先取消。", "project_busy", {"job_id": active.id})
    segments = _segments_for_project(db, project.id)
    if not segments:
        raise ValidationAppError("项目还没有片段，请先导入对话。", "no_segments")
    by_id = {s.id: s for s in segments}
    if payload.segment_ids is not None:
        if not payload.segment_ids:
            raise ValidationAppError("segment_ids 不能为空列表。", "empty_segment_ids")
        seen: set[str] = set()
        ordered: list[str] = []
        for sid in payload.segment_ids:
            if sid not in by_id:
                raise ValidationAppError("指定的片段不属于该项目或已被删除。", "segment_not_found", {"segment_id": sid})
            if sid not in seen:
                seen.add(sid)
                ordered.append(sid)
        candidates = [by_id[sid] for sid in ordered]
    else:
        candidates = segments
    if payload.force:
        targets = candidates
    else:
        targets = [s for s in candidates if s.status != C.SEGMENT_READY]
        if not targets:
            raise ConflictError(
                "所有目标片段均已生成且为最新，无需重复生成；如需重新生成请使用“重新生成”。",
                "nothing_to_generate",
            )
    if len(targets) > 300:
        raise ValidationAppError("单次生成任务最多包含 300 个片段。", "too_many_segments")
    # Reset stale failures for the new attempt.
    job = GenerationJob(
        project_id=project.id,
        status=C.JOB_QUEUED,
        progress=0.0,
        current_step=C.JOB_STEP_LABELS[C.JOB_QUEUED],
        job_type="project",
        target_segment_ids=[s.id for s in targets],
        failed_segment_ids=[],
        total_segments=len(targets),
        provider=settings.tts_provider,
    )
    db.add(job)
    for seg in targets:
        seg.status = C.SEGMENT_QUEUED
        seg.error_message = None
    project.latest_mix_asset_id = None
    db.commit()
    db.refresh(job)
    return _dispatch(db, runner, job, settings)


def create_segment_job(
    db: Session, settings: Settings, runner: TaskRunner, segment_id: str, force: bool = True
) -> GenerationJob:
    seg = db.get(DialogueSegment, segment_id)
    if seg is None:
        raise NotFoundError("片段不存在或已被删除", "segment_not_found")
    project = get_project(db, seg.project_id)
    active = _active_job(db, project.id)
    if active is not None:
        raise ConflictError("当前项目已有生成任务在运行，请等待完成或先取消。", "project_busy", {"job_id": active.id})
    if seg.status in C.ACTIVE_SEGMENT_STATUSES:
        raise ConflictError("该片段正在生成中。", "segment_busy")
    if not force and seg.status == C.SEGMENT_READY:
        raise ConflictError("该片段已生成且为最新，如需重新生成请使用 force=true。", "nothing_to_generate")
    job = GenerationJob(
        project_id=project.id,
        status=C.JOB_QUEUED,
        progress=0.0,
        current_step=C.JOB_STEP_LABELS[C.JOB_QUEUED],
        job_type="segment",
        target_segment_ids=[seg.id],
        failed_segment_ids=[],
        total_segments=1,
        provider=settings.tts_provider,
    )
    db.add(job)
    seg.status = C.SEGMENT_QUEUED
    seg.error_message = None
    project.latest_mix_asset_id = None
    db.commit()
    db.refresh(job)
    return _dispatch(db, runner, job, settings)


def cancel_job(db: Session, runner: TaskRunner, job_id: str) -> GenerationJob:
    job = get_job(db, job_id)
    if job.status in C.TERMINAL_JOB_STATUSES:
        if job.status == C.JOB_CANCELLED:
            return job
        raise ConflictError("任务已结束，无法取消。", "job_not_active", {"status": job.status})
    job.cancel_requested = True
    db.commit()
    cancelled_before_start = False
    if job.status == C.JOB_QUEUED:
        try:
            cancelled_before_start = runner.cancel(job.id, job.rq_job_id)
        except Exception:  # noqa: BLE001
            cancelled_before_start = False
    if cancelled_before_start:
        db.refresh(job)
        if job.status == C.JOB_QUEUED:
            for seg in db.query(DialogueSegment).filter(DialogueSegment.id.in_(job.target_segment_ids or [])).all():
                if seg.status in C.ACTIVE_SEGMENT_STATUSES:
                    seg.status = C.SEGMENT_CANCELLED
                    seg.error_message = "任务已取消"
            job.status = C.JOB_CANCELLED
            job.current_step = "已取消"
            job.error_message = "任务已取消"
            job.finished_at = _now()
            job.current_segment_id = None
            db.commit()
    db.refresh(job)
    return job


def retry_job(db: Session, settings: Settings, runner: TaskRunner, job_id: str) -> GenerationJob:
    old = get_job(db, job_id)
    if old.status not in (C.JOB_FAILED, C.JOB_CANCELLED):
        raise ConflictError("只有失败或已取消的任务可以重试。", "job_not_retryable", {"status": old.status})
    project = get_project(db, old.project_id)
    active = _active_job(db, project.id)
    if active is not None:
        raise ConflictError("当前项目已有生成任务在运行，请等待完成或先取消。", "project_busy", {"job_id": active.id})
    segments = _segments_for_project(db, project.id)
    by_id = {s.id: s for s in segments}
    original_targets = [sid for sid in (old.target_segment_ids or []) if sid in by_id]
    preferred = [sid for sid in (old.failed_segment_ids or original_targets) if sid in by_id]
    retry_ids = [sid for sid in preferred if by_id[sid].status != C.SEGMENT_READY]
    if not retry_ids:
        retry_ids = original_targets
    if not retry_ids:
        raise ValidationAppError("原任务涉及的片段已被删除，没有可重试的内容。", "nothing_to_retry")

    new_job = GenerationJob(
        project_id=project.id,
        status=C.JOB_QUEUED,
        progress=0.0,
        current_step=C.JOB_STEP_LABELS[C.JOB_QUEUED],
        job_type=old.job_type,
        target_segment_ids=retry_ids,
        failed_segment_ids=[],
        total_segments=len(retry_ids),
        provider=settings.tts_provider,
        retry_of=old.id,
    )
    db.add(new_job)
    for sid in retry_ids:
        seg = by_id[sid]
        seg.status = C.SEGMENT_QUEUED
        seg.error_message = None
    project.latest_mix_asset_id = None
    db.commit()
    db.refresh(new_job)
    return _dispatch(db, runner, new_job, settings)


def latest_job_for_project(db: Session, project_id: str) -> GenerationJob | None:
    return (
        db.query(GenerationJob)
        .filter(GenerationJob.project_id == project_id)
        .order_by(GenerationJob.created_at.desc())
        .first()
    )
