"""Export timeline to MP3 / WAV / SRT with loudness normalization and AI metadata."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from .. import constants as C
from ..config import Settings
from ..errors import AppError, ConflictError, NotFoundError, ValidationAppError
from ..models import AudioAsset, DialogueSegment, GenerationJob, Project, new_id
from ..schemas import AssetOut, ExportRequest, ExportResponse
from .audio_processing import (
    build_srt,
    get_duration,
    mix_timeline,
    normalize_and_encode,
)
from .presenters import asset_out
from .project_service import get_project
from .storage import ensure_export_dir, ensure_project_dirs, remove_file_if_exists, resolve_rel_path, sanitize_filename, to_rel_path
from .timing import check_timeline

logger = logging.getLogger(__name__)


def export_project(
    db: Session, settings: Settings, project_id: str, payload: ExportRequest
) -> ExportResponse:
    project = get_project(db, project_id)
    active = db.query(GenerationJob).filter(
        GenerationJob.project_id == project.id, GenerationJob.status.in_(list(C.ACTIVE_JOB_STATUSES))
    ).first()
    if active is not None:
        raise ConflictError("当前有生成任务正在运行，请等待完成后再导出。", "project_busy")
    segments = list(
        db.query(DialogueSegment)
        .filter(DialogueSegment.project_id == project.id)
        .order_by(DialogueSegment.sort_order)
        .all()
    )
    if not segments:
        raise ValidationAppError("项目还没有片段，无法导出。请先导入对话并生成语音。", "no_segments")
    issues = check_timeline(segments)
    if issues:
        raise ValidationAppError(issues[0]["message"], issues[0]["code"] or "invalid_timeline", {"issues": issues})

    formats = ["mp3", "wav", "srt"] if payload.format == "all" else [payload.format]
    needs_audio = any(f in ("mp3", "wav") for f in formats)
    if needs_audio:
        not_ready = [s for s in segments if s.status != C.SEGMENT_READY or not s.generated_audio_path]
        if not_ready:
            raise ConflictError(
                f"还有 {len(not_ready)} 个片段未生成或待更新，请先生成全部片段再导出音频。",
                "segments_not_ready",
                {"segment_ids": [s.id for s in not_ready]},
            )
        for seg in segments:
            p = resolve_rel_path(seg.generated_audio_path, settings)
            if p is None or not p.is_file():
                raise ConflictError("部分片段音频文件缺失，请重新生成对应片段。", "segment_audio_missing")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = sanitize_filename(project.name.replace(" ", "_"), fallback="project", max_length=40)
    out_dir = ensure_export_dir(project.id, settings)
    total_duration = round(max(s.end_time for s in segments), 3)
    created_assets: list[AudioAsset] = []
    temp_input: Path | None = None

    try:
        if needs_audio:
            clips: list[tuple[Path, float, float, str]] = []
            for seg in segments:
                clips.append(
                    (
                        resolve_rel_path(seg.generated_audio_path, settings),  # type: ignore[arg-type]
                        float(seg.start_time),
                        float(seg.actual_duration or (seg.end_time - seg.start_time)),
                        seg.id,
                    )
                )
            dirs = ensure_project_dirs(project.id, settings)
            temp_input = dirs["work"] / f"export_mix_{uuid.uuid4().hex}.wav"
            mix_timeline(clips, total_duration, temp_input, settings, loudnorm=False)
            for fmt in formats:
                if fmt not in ("mp3", "wav"):
                    continue
                filename = f"{base_name}_{stamp}.{fmt}"
                out_path = out_dir / filename
                if out_path.exists():
                    filename = f"{base_name}_{stamp}_{new_id()[:4]}.{fmt}"
                    out_path = out_dir / filename
                normalize_and_encode(
                    temp_input,
                    out_path,
                    fmt,
                    settings,
                    metadata={
                        "title": project.name,
                        "album": project.name,
                        "comment": C.AI_AUDIO_MARKER,
                        "genre": "AI Generated Speech",
                    },
                    two_pass=True,
                )
                duration = total_duration
                try:
                    duration = round(get_duration(out_path, settings), 3)
                except AppError:
                    pass
                asset = AudioAsset(
                    id=new_id(),
                    project_id=project.id,
                    kind=C.ASSET_EXPORT,
                    file_path=to_rel_path(out_path, settings),
                    filename=filename,
                    format=fmt,
                    duration=duration,
                    file_size=out_path.stat().st_size,
                    meta={
                        "ai_generated": True,
                        "loudness_target_lufs": -16.0,
                        "true_peak_db": -1.5,
                        "source": "timeline",
                    },
                )
                db.add(asset)
                created_assets.append(asset)
        if "srt" in formats:
            filename = f"{base_name}_{stamp}.srt"
            out_path = out_dir / filename
            if out_path.exists():
                filename = f"{base_name}_{stamp}_{new_id()[:4]}.srt"
                out_path = out_dir / filename
            content = build_srt(segments)
            out_path.write_text(content, encoding="utf-8", newline="\n")
            asset = AudioAsset(
                id=new_id(),
                project_id=project.id,
                kind=C.ASSET_EXPORT,
                file_path=to_rel_path(out_path, settings),
                filename=filename,
                format="srt",
                duration=total_duration,
                file_size=out_path.stat().st_size,
                meta={"entries": len(segments), "encoding": "utf-8"},
            )
            db.add(asset)
            created_assets.append(asset)
        db.commit()
        for asset in created_assets:
            db.refresh(asset)
        logger.info("Export completed project=%s formats=%s", project.id, formats)
        return ExportResponse(
            project_id=project.id,
            project_name=project.name,
            files=[asset_out(a) for a in created_assets],
        )
    except AppError:
        db.rollback()
        for asset in created_assets:
            p = resolve_rel_path(asset.file_path, settings)
            remove_file_if_exists(p, settings)
        raise
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        for asset in created_assets:
            p = resolve_rel_path(asset.file_path, settings)
            remove_file_if_exists(p, settings)
        logger.exception("Export failed for project %s", project_id)
        raise AppError(500, "export_failed", "导出失败，请稍后重试或查看后端日志。") from exc
    finally:
        if temp_input is not None:
            remove_file_if_exists(temp_input, settings)


def get_asset_or_404(db: Session, asset_id: str) -> AudioAsset:
    asset = db.get(AudioAsset, asset_id)
    if asset is None:
        raise NotFoundError("文件不存在或已过期", "file_not_found")
    return asset
