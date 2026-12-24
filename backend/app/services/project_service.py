"""Project and dialogue segment business logic."""
from __future__ import annotations

import math
import shutil
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import constants as C
from ..config import Settings
from ..errors import ConflictError, NotFoundError, ValidationAppError
from ..models import AudioAsset, DialogueSegment, GenerationJob, Project, VoiceProfile, new_id
from ..schemas import (
    AutoLayoutRequest,
    AutoLayoutResponse,
    FitAdvisory,
    ImportRequest,
    ImportResponse,
    ProjectCreate,
    ProjectUpdate,
    RoleVoiceBindRequest,
    SegmentCreate,
    SegmentOut,
    SegmentUpdate,
    TimelineValidationOut,
    ValidationIssue,
)
from .dialogue_parser import parse_dialogue
from .presenters import project_out, segment_out
from .storage import ensure_project_dirs, remove_tree, resolve_rel_path, remove_file_if_exists
from .timing import (
    check_timeline,
    compute_auto_layout,
    estimate_speech_duration,
    fit_advisory,
    natural_layout,
    round3,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fmt_t(seconds: float) -> str:
    minutes, sec = divmod(max(0.0, seconds), 60.0)
    return f"{int(minutes):02d}:{sec:06.3f}"


# --------------------------------------------------------------------------- project CRUD
def list_projects(db: Session, settings: Settings) -> list[Project]:
    return list(db.scalars(select(Project).order_by(Project.updated_at.desc(), Project.created_at.desc())).all())


def get_project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise NotFoundError("项目不存在或已被删除", "project_not_found")
    return project


def create_project(db: Session, settings: Settings, payload: ProjectCreate) -> Project:
    project = Project(name=payload.name, description=payload.description or "")
    db.add(project)
    db.commit()
    db.refresh(project)
    ensure_project_dirs(project.id, settings)
    return project


def update_project(db: Session, project_id: str, payload: ProjectUpdate) -> Project:
    project = get_project(db, project_id)
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        project.name = data["name"]
    if "description" in data and data["description"] is not None:
        project.description = data["description"]
    project.updated_at = _now()
    db.commit()
    db.refresh(project)
    return project


def delete_project(db: Session, settings: Settings, project_id: str) -> None:
    project = get_project(db, project_id)
    _ensure_no_active_job(db, project.id)
    # Remove generated files and exports before deleting DB rows.
    remove_tree(settings.projects_dir / project.id, settings)
    remove_tree(settings.exports_dir / project.id, settings)
    db.delete(project)
    db.commit()


def _segments(db: Session, project_id: str) -> list[DialogueSegment]:
    return list(
        db.scalars(
            select(DialogueSegment)
            .where(DialogueSegment.project_id == project_id)
            .order_by(DialogueSegment.sort_order, DialogueSegment.created_at)
        ).all()
    )


def _active_job(db: Session, project_id: str) -> GenerationJob | None:
    return db.scalar(
        select(GenerationJob)
        .where(GenerationJob.project_id == project_id, GenerationJob.status.in_(list(C.ACTIVE_JOB_STATUSES)))
        .order_by(GenerationJob.created_at.desc())
    )


def _ensure_no_active_job(db: Session, project_id: str) -> None:
    job = _active_job(db, project_id)
    if job is not None:
        raise ConflictError(
            "当前项目有生成任务正在运行，请等待完成或取消任务后再修改内容。",
            "project_busy",
            {"job_id": job.id, "status": job.status},
        )


def _require_voice(db: Session, voice_id: str | None) -> VoiceProfile | None:
    if not voice_id:
        return None
    voice = db.get(VoiceProfile, voice_id)
    if voice is None:
        raise ValidationAppError("所选音色不存在或已被删除，请重新选择。", "voice_not_found")
    return voice


def _default_voice_id(db: Session, requested: str | None) -> str | None:
    if requested:
        voice = _require_voice(db, requested)
        return voice.id if voice else None
    voice = db.scalar(
        select(VoiceProfile).where(VoiceProfile.type == C.VOICE_PRESET).order_by(VoiceProfile.created_at)
    )
    if voice is None:
        voice = db.scalar(select(VoiceProfile).order_by(VoiceProfile.created_at))
    return voice.id if voice else None


def _sync_project_after_change(db: Session, project: Project, clear_mix: bool = True) -> None:
    ends = [
        float(x)
        for x in db.scalars(select(DialogueSegment.end_time).where(DialogueSegment.project_id == project.id)).all()
        if x is not None
    ]
    project.total_duration = round(max(ends), 3) if ends else 0.0
    if clear_mix:
        project.latest_mix_asset_id = None
    project.updated_at = _now()


# --------------------------------------------------------------------------- import & layout
def import_dialogue(db: Session, settings: Settings, project_id: str, payload: ImportRequest) -> ImportResponse:
    project = get_project(db, project_id)
    _ensure_no_active_job(db, project.id)
    entries = parse_dialogue(payload.text)
    if not entries:
        raise ValidationAppError("没有解析到有效的对话行，请粘贴至少一行文本。", "empty_import")
    if len(entries) > settings.max_segments_per_project:
        raise ValidationAppError(
            f"单次导入片段过多（{len(entries)} 段），最多支持 {settings.max_segments_per_project} 段。",
            "too_many_segments",
        )
    for idx, entry in enumerate(entries, start=1):
        if len(entry.text) > settings.max_segment_text_length:
            raise ValidationAppError(
                f"第 {idx} 行台词超过 {settings.max_segment_text_length} 字，请拆分后重试。",
                "text_too_long",
            )

    existing = _segments(db, project.id)
    if not payload.replace_existing and len(existing) + len(entries) > settings.max_segments_per_project:
        raise ValidationAppError(
            f"项目片段总数不能超过 {settings.max_segments_per_project} 段。", "too_many_segments"
        )

    default_voice_id = _default_voice_id(db, payload.default_voice_id)
    role_map: dict[str, str] = {}
    for role, vid in (payload.role_voice_map or {}).items():
        if vid:
            voice = _require_voice(db, vid)
            role_map[role.strip()] = voice.id if voice else vid

    warnings: list[str] = []
    base_offset = 0.0
    next_order = 0
    if payload.replace_existing:
        # Remove old segments and any of their generated files.
        old_dir = settings.projects_dir / project.id / "segments"
        remove_tree(old_dir, settings)
        for seg in existing:
            db.delete(seg)
        db.flush()
        next_order = 0
        base_offset = 0.0
    elif existing:
        next_order = max(s.sort_order for s in existing) + 1
        base_offset = round3(max(s.end_time for s in existing) + payload.gap)

    texts = [e.text for e in entries]
    if payload.auto_layout and payload.total_duration is not None:
        schedule = compute_auto_layout(texts, payload.total_duration, payload.gap, min_duration=0.8)
    else:
        if payload.total_duration is not None and not payload.auto_layout:
            warnings.append("未启用自动排布，已忽略 total_duration，按每段台词的自然时长排布。")
        schedule = natural_layout(texts, payload.gap)

    schedule = [(round3(s + base_offset), round3(e + base_offset)) for s, e in schedule]
    if schedule and schedule[-1][1] > settings.max_total_duration_seconds:
        raise ValidationAppError("时间轴总时长超出上限，请缩短文本或时间范围。", "timeline_too_long")
    if schedule and schedule[-1][1] > 7200:
        raise ValidationAppError("时间轴总时长不能超过 7200 秒。", "timeline_too_long")

    created: list[DialogueSegment] = []
    for i, (entry, (start, end)) in enumerate(zip(entries, schedule)):
        seg = DialogueSegment(
            project_id=project.id,
            speaker_name=entry.speaker_name,
            text=entry.text,
            voice_id=role_map.get(entry.speaker_name, default_voice_id),
            start_time=start,
            end_time=end,
            speed=1.0,
            volume=1.0,
            emotion="neutral",
            allow_overrun=False,
            sort_order=next_order + i,
            status=C.SEGMENT_DRAFT,
        )
        db.add(seg)
        created.append(seg)
    db.flush()

    # Advisories for infeasible time windows (e.g. auto layout with too little time).
    for i, seg in enumerate(created):
        adv = fit_advisory(seg.id, seg.text, seg.start_time, seg.end_time, seg.speed, seg.allow_overrun)
        if not adv["feasible"]:
            warnings.append(f"第 {i + 1} 段（{seg.speaker_name}）：{adv['message']}")
    _sync_project_after_change(db, project)
    db.commit()
    db.refresh(project)
    for seg in created:
        db.refresh(seg)
    return ImportResponse(
        project=project_out(db, project),
        segments=[segment_out(s) for s in created],
        warnings=warnings,
        parsed_count=len(created),
    )


def auto_layout_project(
    db: Session, settings: Settings, project_id: str, payload: AutoLayoutRequest
) -> AutoLayoutResponse:
    project = get_project(db, project_id)
    _ensure_no_active_job(db, project.id)
    segments = _segments(db, project.id)
    if not segments:
        raise ValidationAppError("项目还没有任何片段，请先导入对话。", "no_segments")
    schedule = compute_auto_layout(
        [s.text for s in segments], payload.total_duration, payload.gap, payload.min_duration
    )
    warnings: list[str] = []
    changed_any = False
    for i, (seg, (start, end)) in enumerate(zip(segments, schedule)):
        if abs(seg.start_time - start) > 1e-6 or abs(seg.end_time - end) > 1e-6:
            seg.start_time = start
            seg.end_time = end
            changed_any = True
            if seg.generated_audio_path:
                seg.status = C.SEGMENT_STALE
            elif seg.status in (C.SEGMENT_READY, C.SEGMENT_STALE, C.SEGMENT_FAILED, C.SEGMENT_CANCELLED):
                seg.status = C.SEGMENT_DRAFT
            seg.actual_duration = None
            seg.error_message = None
        adv = fit_advisory(seg.id, seg.text, start, end, seg.speed, seg.allow_overrun)
        if not adv["feasible"]:
            warnings.append(f"第 {i + 1} 段（{seg.speaker_name}）：{adv['message']}")
    _sync_project_after_change(db, project, clear_mix=True)
    db.commit()
    db.refresh(project)
    fresh = _segments(db, project.id)
    return AutoLayoutResponse(
        project=project_out(db, project), segments=[segment_out(s) for s in fresh], warnings=warnings
    )


def bind_role_voices(
    db: Session, settings: Settings, project_id: str, payload: RoleVoiceBindRequest
) -> tuple[Project, list[DialogueSegment]]:
    project = get_project(db, project_id)
    _ensure_no_active_job(db, project.id)
    mapping = {k.strip(): (v or "").strip() for k, v in (payload.mapping or {}).items()}
    if not mapping:
        raise ValidationAppError("请至少为一个角色选择音色。", "empty_mapping")
    resolved: dict[str, str] = {}
    for role, vid in mapping.items():
        if not vid:
            continue
        voice = _require_voice(db, vid)
        if voice:
            resolved[role] = voice.id
    if not resolved:
        raise ValidationAppError("请至少为一个角色选择有效音色。", "empty_mapping")
    changed_any = False
    segments = _segments(db, project.id)
    matched_roles = {s.speaker_name for s in segments}
    unknown = [r for r in resolved if r not in matched_roles]
    if unknown:
        raise ValidationAppError(f"项目中不存在这些角色：{'、'.join(unknown)}", "role_not_found")
    for seg in segments:
        new_voice = resolved.get(seg.speaker_name)
        if new_voice and seg.voice_id != new_voice:
            seg.voice_id = new_voice
            changed_any = True
            if seg.generated_audio_path:
                seg.status = C.SEGMENT_STALE
            elif seg.status in (C.SEGMENT_READY, C.SEGMENT_STALE, C.SEGMENT_FAILED, C.SEGMENT_CANCELLED):
                seg.status = C.SEGMENT_DRAFT
            seg.error_message = None
            seg.updated_at = _now()
    if changed_any:
        _sync_project_after_change(db, project, clear_mix=True)
    db.commit()
    db.refresh(project)
    return project, _segments(db, project.id)


# --------------------------------------------------------------------------- segment CRUD
def _check_new_times(
    start: float, end: float, others: list[DialogueSegment], self_id: str | None = None
) -> None:
    if not (math.isfinite(start) and math.isfinite(end)) or start < 0:
        raise ValidationAppError("时间必须是非负数字。", "time_invalid")
    if end <= start + 1e-6:
        raise ValidationAppError(
            f"结束时间（{end:.3f}s）必须晚于开始时间（{start:.3f}s）。", "time_range_invalid"
        )
    for other in others:
        if self_id and other.id == self_id:
            continue
        if other.start_time < end - 1e-3 and other.end_time > start + 1e-3:
            raise ValidationAppError(
                f"时间重叠：与「{other.speaker_name}」的片段（{_fmt_t(other.start_time)}–{_fmt_t(other.end_time)}）"
                f"重叠，请调整开始或结束时间。",
                "timeline_overlap",
                {"segment_id": other.id, "start_time": other.start_time, "end_time": other.end_time},
            )


def _find_segment(db: Session, segment_id: str) -> DialogueSegment:
    seg = db.get(DialogueSegment, segment_id)
    if seg is None:
        raise NotFoundError("片段不存在或已被删除", "segment_not_found")
    return seg


def create_segment(db: Session, settings: Settings, project_id: str, payload: SegmentCreate) -> DialogueSegment:
    project = get_project(db, project_id)
    _ensure_no_active_job(db, project.id)
    others = _segments(db, project.id)
    if len(others) >= settings.max_segments_per_project:
        raise ValidationAppError(f"项目片段总数不能超过 {settings.max_segments_per_project} 段。", "too_many_segments")
    voice = _require_voice(db, payload.voice_id)
    if "start_time" in payload.model_fields_set:
        start = float(payload.start_time)
    else:
        start = round3(max((s.end_time for s in others), default=-0.2) + 0.2)
    if payload.end_time is not None:
        end = float(payload.end_time)
    else:
        duration = max(1.0, round(estimate_speech_duration(payload.text) + 0.35, 2))
        end = round3(start + duration)
    _check_new_times(start, end, others)
    if end > settings.max_total_duration_seconds or end > 7200:
        raise ValidationAppError("时间轴总时长超出上限。", "timeline_too_long")
    seg = DialogueSegment(
        project_id=project.id,
        speaker_name=payload.speaker_name,
        text=payload.text,
        voice_id=voice.id if voice else None,
        start_time=round3(start),
        end_time=round3(end),
        speed=payload.speed,
        volume=payload.volume,
        emotion=payload.emotion,
        allow_overrun=payload.allow_overrun,
        sort_order=max((s.sort_order for s in others), default=-1) + 1,
        status=C.SEGMENT_DRAFT,
    )
    db.add(seg)
    db.flush()
    _sync_project_after_change(db, project, clear_mix=False)
    db.commit()
    db.refresh(seg)
    return seg


def update_segment(db: Session, settings: Settings, segment_id: str, payload: SegmentUpdate) -> tuple[Project, DialogueSegment]:
    seg = _find_segment(db, segment_id)
    project = get_project(db, seg.project_id)
    _ensure_no_active_job(db, project.id)
    if seg.status in C.ACTIVE_SEGMENT_STATUSES:
        raise ConflictError("该片段正在生成中，请等待完成或取消任务后再修改。", "segment_busy")
    data = payload.model_dump(exclude_unset=True)
    others = _segments(db, project.id)

    # Voice & text validation.
    if "voice_id" in data:
        if data["voice_id"]:
            _require_voice(db, data["voice_id"])
        else:
            data["voice_id"] = None

    new_start = float(data.get("start_time", seg.start_time)) if data.get("start_time") is not None else seg.start_time
    new_end = float(data.get("end_time", seg.end_time)) if data.get("end_time") is not None else seg.end_time
    if "start_time" in data or "end_time" in data:
        _check_new_times(new_start, new_end, others, self_id=seg.id)
        if new_end > settings.max_total_duration_seconds or new_end > 7200:
            raise ValidationAppError("时间轴总时长超出上限。", "timeline_too_long")

    audio_fields = {"text", "voice_id", "start_time", "end_time", "speed", "volume", "emotion", "allow_overrun"}
    changed_audio = False
    for field in ("speaker_name", "text", "voice_id", "speed", "volume", "emotion", "allow_overrun"):
        if field not in data:
            continue
        value = data[field]
        if field in ("speaker_name", "text", "speed", "volume", "allow_overrun") and value is None:
            continue
        old = getattr(seg, field)
        if old != value:
            setattr(seg, field, value)
            if field in audio_fields:
                changed_audio = True
    if "start_time" in data and data["start_time"] is not None:
        if abs(seg.start_time - new_start) > 1e-6:
            seg.start_time = round3(new_start)
            changed_audio = True
    if "end_time" in data and data["end_time"] is not None:
        if abs(seg.end_time - new_end) > 1e-6:
            seg.end_time = round3(new_end)
            changed_audio = True

    if changed_audio:
        if seg.generated_audio_path:
            seg.status = C.SEGMENT_STALE
        else:
            seg.status = C.SEGMENT_DRAFT
        seg.actual_duration = None
        seg.error_message = None
        seg.generation_meta = None
        seg.updated_at = _now()
        _sync_project_after_change(db, project, clear_mix=True)
    else:
        seg.updated_at = _now()
        project.updated_at = _now()
        _sync_project_after_change(db, project, clear_mix=False)
    db.commit()
    db.refresh(seg)
    db.refresh(project)
    return project, seg


def delete_segment(db: Session, settings: Settings, segment_id: str) -> tuple[Project, list[DialogueSegment]]:
    seg = _find_segment(db, segment_id)
    project = get_project(db, seg.project_id)
    _ensure_no_active_job(db, project.id)
    if seg.status in C.ACTIVE_SEGMENT_STATUSES:
        raise ConflictError("该片段正在生成中，请等待完成或取消任务后再删除。", "segment_busy")
    path = resolve_rel_path(seg.generated_audio_path, settings)
    remove_file_if_exists(path, settings)
    db.delete(seg)
    db.flush()
    remaining = _segments(db, project.id)
    for i, item in enumerate(remaining):
        item.sort_order = i
    _sync_project_after_change(db, project, clear_mix=True)
    db.commit()
    db.refresh(project)
    return project, _segments(db, project.id)


def duplicate_segment(db: Session, settings: Settings, segment_id: str) -> tuple[Project, DialogueSegment]:
    seg = _find_segment(db, segment_id)
    project = get_project(db, seg.project_id)
    _ensure_no_active_job(db, project.id)
    segments = _segments(db, project.id)
    if len(segments) >= settings.max_segments_per_project:
        raise ValidationAppError(f"项目片段总数不能超过 {settings.max_segments_per_project} 段。", "too_many_segments")
    duration = seg.end_time - seg.start_time
    last_end = max((s.end_time for s in segments), default=0.0)
    start = round3(last_end + 0.2)
    end = round3(start + duration)
    if end > settings.max_total_duration_seconds or end > 7200:
        raise ValidationAppError("时间轴总时长超出上限，无法继续复制片段。", "timeline_too_long")
    copy = DialogueSegment(
        project_id=project.id,
        speaker_name=seg.speaker_name,
        text=seg.text,
        voice_id=seg.voice_id,
        start_time=start,
        end_time=end,
        speed=seg.speed,
        volume=seg.volume,
        emotion=seg.emotion,
        allow_overrun=seg.allow_overrun,
        sort_order=max((s.sort_order for s in segments), default=-1) + 1,
        status=C.SEGMENT_DRAFT,
    )
    db.add(copy)
    db.flush()
    _sync_project_after_change(db, project, clear_mix=True)
    db.commit()
    db.refresh(copy)
    db.refresh(project)
    return project, copy


def reorder_segments(db: Session, settings: Settings, project_id: str, segment_ids: list[str]) -> tuple[Project, list[DialogueSegment]]:
    project = get_project(db, project_id)
    _ensure_no_active_job(db, project.id)
    segments = _segments(db, project.id)
    current_ids = [s.id for s in segments]
    if len(segment_ids) != len(current_ids) or set(segment_ids) != set(current_ids):
        raise ValidationAppError("排序列表与项目片段不一致，请刷新后重试。", "invalid_reorder")
    by_id = {s.id: s for s in segments}
    # Reordering cards moves the dialogue into the existing chronological time slots.
    windows = sorted([(s.start_time, s.end_time) for s in segments], key=lambda w: (w[0], w[1]))
    changed_any = False
    for i, sid in enumerate(segment_ids):
        seg = by_id[sid]
        seg.sort_order = i
        start, end = windows[i]
        if abs(seg.start_time - start) > 1e-6 or abs(seg.end_time - end) > 1e-6:
            seg.start_time, seg.end_time = round3(start), round3(end)
            changed_any = True
            if seg.generated_audio_path:
                seg.status = C.SEGMENT_STALE
            elif seg.status in (C.SEGMENT_READY, C.SEGMENT_STALE):
                seg.status = C.SEGMENT_DRAFT
            seg.actual_duration = None
            seg.error_message = None
            seg.generation_meta = None
            seg.updated_at = _now()
    _sync_project_after_change(db, project, clear_mix=changed_any)
    db.commit()
    db.refresh(project)
    return project, _segments(db, project.id)


# --------------------------------------------------------------------------- validation
def validate_project(db: Session, project_id: str) -> TimelineValidationOut:
    project = get_project(db, project_id)
    segments = _segments(db, project.id)
    issues = check_timeline(segments)
    advisories: list[FitAdvisory] = []
    for seg in segments:
        adv = fit_advisory(seg.id, seg.text, seg.start_time, seg.end_time, seg.speed, seg.allow_overrun)
        advisories.append(FitAdvisory(**adv))
    return TimelineValidationOut(
        valid=not issues,
        issues=[ValidationIssue(**issue) for issue in issues],
        advisories=advisories,
        total_duration=round(max((s.end_time for s in segments), default=0.0), 3),
    )


def project_audio_ready(db: Session, project_id: str) -> tuple[bool, list[DialogueSegment], list[DialogueSegment]]:
    segments = _segments(db, project_id)
    not_ready = [s for s in segments if s.status != C.SEGMENT_READY]
    return (bool(segments) and not not_ready), segments, not_ready
