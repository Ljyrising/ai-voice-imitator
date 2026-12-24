"""ORM -> response schema conversion and URL construction."""
from __future__ import annotations

from .. import constants as C
from ..models import AudioAsset, DialogueSegment, GenerationJob, Project, VoiceProfile
from ..schemas import AssetOut, JobOut, ProjectOut, SegmentOut, VoiceOut


def project_out(db, project: Project) -> ProjectOut:
    segments = list(project.segments)
    ready = sum(1 for s in segments if s.status == C.SEGMENT_READY)
    mix_url: str | None = None
    if project.latest_mix_asset_id:
        asset = db.get(AudioAsset, project.latest_mix_asset_id)
        if asset is not None:
            mix_url = f"/api/files/{asset.id}?inline=1"
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description or "",
        total_duration=round(project.total_duration or 0.0, 3),
        latest_mix_asset_id=project.latest_mix_asset_id,
        created_at=project.created_at,
        updated_at=project.updated_at,
        segment_count=len(segments),
        ready_count=ready,
        latest_mix_url=mix_url,
    )


def segment_out(seg: DialogueSegment) -> SegmentOut:
    audio_url: str | None = None
    if seg.status == C.SEGMENT_READY and seg.generated_audio_path:
        version = int(seg.updated_at.timestamp()) if seg.updated_at else 0
        audio_url = f"/api/segments/{seg.id}/audio?v={version}"
    return SegmentOut(
        id=seg.id,
        project_id=seg.project_id,
        speaker_name=seg.speaker_name,
        text=seg.text,
        voice_id=seg.voice_id,
        start_time=round(seg.start_time, 3),
        end_time=round(seg.end_time, 3),
        speed=seg.speed,
        volume=seg.volume,
        emotion=seg.emotion,
        allow_overrun=seg.allow_overrun,
        sort_order=seg.sort_order,
        status=seg.status,
        generated_audio_path=seg.generated_audio_path,
        actual_duration=round(seg.actual_duration, 3) if seg.actual_duration is not None else None,
        error_message=seg.error_message,
        generation_meta=seg.generation_meta,
        created_at=seg.created_at,
        updated_at=seg.updated_at,
        audio_url=audio_url,
    )


def voice_out(voice: VoiceProfile, warnings: list[str] | None = None) -> VoiceOut:
    return VoiceOut(
        id=voice.id,
        name=voice.name,
        type=voice.type,
        description=voice.description or "",
        scenario=voice.scenario or "",
        reference_text=voice.reference_text or "",
        consent_confirmed=voice.consent_confirmed,
        delete_original_after_generation=voice.delete_original_after_generation,
        sample_duration=round(voice.sample_duration or 0.0, 3),
        created_at=voice.created_at,
        preview_url=f"/api/voices/{voice.id}/preview?v={int(voice.created_at.timestamp())}",
        warnings=list(warnings or []),
    )


def job_out(job: GenerationJob) -> JobOut:
    return JobOut(
        id=job.id,
        project_id=job.project_id,
        status=job.status,
        progress=round(job.progress or 0.0, 1),
        current_step=job.current_step,
        error_message=job.error_message,
        job_type=job.job_type,
        target_segment_ids=list(job.target_segment_ids or []),
        failed_segment_ids=list(job.failed_segment_ids or []),
        current_segment_id=job.current_segment_id,
        current_segment_index=job.current_segment_index or 0,
        total_segments=job.total_segments or 0,
        provider=job.provider,
        result_asset_id=job.result_asset_id,
        metrics=job.metrics,
        retry_of=job.retry_of,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        step_label=C.JOB_STEP_LABELS.get(job.status, job.current_step),
    )


def asset_out(asset: AudioAsset) -> AssetOut:
    return AssetOut(
        id=asset.id,
        project_id=asset.project_id,
        kind=asset.kind,
        format=asset.format,
        duration=round(asset.duration or 0.0, 3),
        file_size=asset.file_size,
        filename=asset.filename,
        created_at=asset.created_at,
        download_url=f"/api/files/{asset.id}",
        inline_url=f"/api/files/{asset.id}?inline=1",
    )
