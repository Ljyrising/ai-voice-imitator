"""Project, import, layout and export endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from ..schemas import (
    AutoLayoutRequest,
    AutoLayoutResponse,
    ExportRequest,
    ExportResponse,
    GenerateRequest,
    ImportRequest,
    ImportResponse,
    JobOut,
    ProjectCreate,
    ProjectDetailOut,
    ProjectOut,
    ProjectSegmentsResponse,
    ProjectUpdate,
    ReorderRequest,
    RoleVoiceBindRequest,
    SegmentCreate,
    SegmentOut,
    TimelineValidationOut,
)
from ..services import export_service, job_service, project_service
from ..services.presenters import job_out, project_out, segment_out
from ..services.task_runner import TaskRunner
from .deps import get_db, get_runner, get_settings

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED, summary="创建项目")
def create_project(payload: ProjectCreate, db: Session = Depends(get_db), settings=Depends(get_settings)):
    project = project_service.create_project(db, settings, payload)
    return project_out(db, project)


@router.get("", response_model=list[ProjectOut], summary="获取项目列表")
def list_projects(db: Session = Depends(get_db), settings=Depends(get_settings)):
    projects = project_service.list_projects(db, settings)
    return [project_out(db, p) for p in projects]


@router.get("/{project_id}", response_model=ProjectDetailOut, summary="获取项目详情")
def get_project(project_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    project = project_service.get_project(db, project_id)
    base = project_out(db, project)
    segments = list(project.segments)
    latest_job = job_service.latest_job_for_project(db, project.id)
    return ProjectDetailOut(
        **base.model_dump(),
        segments=[segment_out(s) for s in segments],
        latest_job=job_out(latest_job) if latest_job else None,
    )


@router.put("/{project_id}", response_model=ProjectOut, summary="更新项目")
def update_project(project_id: str, payload: ProjectUpdate, db: Session = Depends(get_db), settings=Depends(get_settings)):
    project = project_service.update_project(db, project_id, payload)
    return project_out(db, project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除项目及其文件")
def delete_project(project_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    project_service.delete_project(db, settings, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/segments/import",
    response_model=ImportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="批量导入对话文本",
)
def import_segments(
    project_id: str,
    payload: ImportRequest,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    return project_service.import_dialogue(db, settings, project_id, payload)


@router.post(
    "/{project_id}/segments",
    response_model=SegmentOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增单个片段",
)
def create_segment(
    project_id: str,
    payload: SegmentCreate,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    seg = project_service.create_segment(db, settings, project_id, payload)
    return segment_out(seg)


@router.post("/{project_id}/auto-layout", response_model=AutoLayoutResponse, summary="按总时长自动排布")
def auto_layout(
    project_id: str,
    payload: AutoLayoutRequest,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    return project_service.auto_layout_project(db, settings, project_id, payload)


@router.post(
    "/{project_id}/segments/bind-voice",
    response_model=ProjectSegmentsResponse,
    summary="按角色批量绑定音色",
)
def bind_role_voices(
    project_id: str,
    payload: RoleVoiceBindRequest,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    project, segments = project_service.bind_role_voices(db, settings, project_id, payload)
    return ProjectSegmentsResponse(project=project_out(db, project), segments=[segment_out(s) for s in segments])


@router.post(
    "/{project_id}/segments/reorder",
    response_model=ProjectSegmentsResponse,
    summary="调整片段顺序（同步移动时间槽位）",
)
def reorder_segments(
    project_id: str,
    payload: ReorderRequest,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    project, segments = project_service.reorder_segments(db, settings, project_id, payload.segment_ids)
    return ProjectSegmentsResponse(project=project_out(db, project), segments=[segment_out(s) for s in segments])


@router.get("/{project_id}/validate", response_model=TimelineValidationOut, summary="校验时间轴与时长可行性")
def validate_project(project_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    return project_service.validate_project(db, project_id)


@router.post(
    "/{project_id}/generate",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="异步生成全部（或受影响的）片段",
)
def generate_project(
    project_id: str,
    payload: GenerateRequest | None = None,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
    runner: TaskRunner = Depends(get_runner),
):
    payload = payload or GenerateRequest()
    job = job_service.create_project_job(db, settings, runner, project_id, payload)
    return job_out(job)


@router.post("/{project_id}/export", response_model=ExportResponse, summary="导出 MP3 / WAV / SRT")
def export_project(
    project_id: str,
    payload: ExportRequest,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    return export_service.export_project(db, settings, project_id, payload)
