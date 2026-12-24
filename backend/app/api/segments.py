"""Segment-level endpoints."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import constants as C
from ..errors import NotFoundError
from ..schemas import GenerateSegmentRequest, JobOut, SegmentOut, SegmentUpdate
from ..services import job_service, project_service
from ..services.presenters import job_out, segment_out
from ..services.storage import resolve_rel_path
from ..services.task_runner import TaskRunner
from .deps import get_db, get_runner, get_settings

router = APIRouter(prefix="/segments", tags=["segments"])


def _segment_or_404(db: Session, segment_id: str):
    from ..models import DialogueSegment

    seg = db.get(DialogueSegment, segment_id)
    if seg is None:
        raise NotFoundError("片段不存在或已被删除", "segment_not_found")
    return seg


@router.put("/{segment_id}", response_model=SegmentOut, summary="更新片段内容、音色或时间")
def update_segment(
    segment_id: str,
    payload: SegmentUpdate,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    _project, seg = project_service.update_segment(db, settings, segment_id, payload)
    return segment_out(seg)


@router.delete("/{segment_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除片段")
def delete_segment(segment_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    project_service.delete_segment(db, settings, segment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{segment_id}/duplicate",
    response_model=SegmentOut,
    status_code=status.HTTP_201_CREATED,
    summary="复制片段（追加到时间轴末尾）",
)
def duplicate_segment(segment_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    _project, copy = project_service.duplicate_segment(db, settings, segment_id)
    return segment_out(copy)


@router.post(
    "/{segment_id}/generate",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="异步生成单个片段",
)
def generate_segment(
    segment_id: str,
    payload: GenerateSegmentRequest | None = None,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
    runner: TaskRunner = Depends(get_runner),
):
    force = True if payload is None else payload.force
    job = job_service.create_segment_job(db, settings, runner, segment_id, force=force)
    return job_out(job)


@router.get("/{segment_id}/audio", summary="试听单个片段（已拟合时长的 WAV）")
def segment_audio(segment_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    seg = _segment_or_404(db, segment_id)
    if seg.status != C.SEGMENT_READY or not seg.generated_audio_path:
        raise NotFoundError("该片段尚未生成或需要重新生成", "segment_audio_unavailable")
    path: Path | None = resolve_rel_path(seg.generated_audio_path, settings)
    if path is None or not path.is_file():
        raise NotFoundError("片段音频文件不存在，请重新生成", "segment_audio_unavailable")
    return FileResponse(
        path,
        media_type="audio/wav",
        filename=f"segment_{seg.id[:8]}.wav",
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store"},
    )
