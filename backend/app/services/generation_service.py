"""Generation job execution: provider call, cache, timing fit, per-segment isolation, mix."""
from __future__ import annotations

import logging
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from .. import constants as C
from ..config import Settings
from ..database import make_engine, make_session_factory
from ..errors import AppError
from ..models import AudioAsset, DialogueSegment, GenerationJob, Project, VoiceProfile, new_id, utcnow
from . import cache as tts_cache
from .audio_processing import fit_segment_audio, mix_timeline
from .storage import ensure_project_dirs, resolve_rel_path, to_rel_path, remove_file_if_exists
from .timing import check_timeline
from .tts import TTSRequest, get_provider
from .tts.base import BaseTTSProvider

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def run_generation_job(job_id: str, settings: Settings | None = None) -> None:
    """RQ / thread entry point. Opens its own DB session and never raises to worker."""
    settings = settings or Settings()
    settings.ensure_dirs()
    engine = make_engine(settings)
    Session = make_session_factory(engine)
    try:
        with Session() as db:
            job = db.get(GenerationJob, job_id)
            if job is None:
                logger.warning("Job %s not found; skipping", job_id)
                return
            if job.status != C.JOB_QUEUED:
                logger.info("Job %s already in status %s; skipping", job_id, job.status)
                return
            _execute_job(db, job, settings)
    except Exception:  # noqa: BLE001
        logger.exception("Unhandled generation job crash job_id=%s", job_id)
        try:
            with Session() as db:
                job = db.get(GenerationJob, job_id)
                if job and job.status not in C.TERMINAL_JOB_STATUSES:
                    _fail_job_globally(db, job, "任务执行过程中出现未预期错误，请重试或查看后端日志。")
        except Exception:  # noqa: BLE001
            logger.exception("Could not mark crashed job %s as failed", job_id)
    finally:
        engine.dispose()


def _fail_job_globally(db: Session, job: GenerationJob, message: str) -> None:
    job.status = C.JOB_FAILED
    job.current_step = "失败"
    job.error_message = message
    job.finished_at = _now()
    job.current_segment_id = None
    for seg in db.query(DialogueSegment).filter(DialogueSegment.id.in_(job.target_segment_ids or [])).all():
        if seg.status in C.ACTIVE_SEGMENT_STATUSES:
            seg.status = C.SEGMENT_FAILED
            seg.error_message = message
    db.commit()


def _check_cancel(db: Session, job: GenerationJob) -> bool:
    db.refresh(job)
    return bool(job.cancel_requested)


def _finish_cancelled(db: Session, job: GenerationJob) -> None:
    now = _now()
    for seg in db.query(DialogueSegment).filter(DialogueSegment.id.in_(job.target_segment_ids or [])).all():
        if seg.status in C.ACTIVE_SEGMENT_STATUSES:
            seg.status = C.SEGMENT_CANCELLED
            seg.error_message = "任务已取消"
    job.status = C.JOB_CANCELLED
    job.current_step = "已取消"
    job.error_message = "任务已取消"
    job.current_segment_id = None
    job.finished_at = now
    db.commit()
    logger.info("Job %s cancelled", job.id)


def _execute_job(db: Session, job: GenerationJob, settings: Settings) -> None:
    started = time.perf_counter()
    job.status = C.JOB_PREPROCESSING
    job.started_at = _now()
    job.progress = 2.0
    job.current_step = "预处理中"
    job.error_message = None
    db.commit()

    project = db.get(Project, job.project_id)
    if project is None:
        job.status = C.JOB_FAILED
        job.current_step = "失败"
        job.error_message = "项目已不存在，任务终止。"
        job.finished_at = _now()
        db.commit()
        return

    all_segments: list[DialogueSegment] = list(
        db.query(DialogueSegment).filter(DialogueSegment.project_id == project.id).order_by(DialogueSegment.sort_order).all()
    )
    by_id = {seg.id: seg for seg in all_segments}
    targets = [by_id[sid] for sid in (job.target_segment_ids or []) if sid in by_id]
    if not targets:
        job.status = C.JOB_FAILED
        job.current_step = "失败"
        job.error_message = "没有可生成的片段（片段可能已被删除）。"
        job.finished_at = _now()
        job.total_segments = 0
        project.latest_mix_asset_id = None
        db.commit()
        return
    job.total_segments = len(targets)
    project.latest_mix_asset_id = None
    db.commit()

    provider = get_provider(settings)
    health = provider.health()
    if not health.ready:
        msg = f"语音引擎未就绪：{health.message}"
        for seg in targets:
            seg.status = C.SEGMENT_FAILED
            seg.error_message = msg
        job.status = C.JOB_FAILED
        job.current_step = "失败"
        job.error_message = msg
        job.failed_segment_ids = [s.id for s in targets]
        job.finished_at = _now()
        db.commit()
        return

    # Pre-validate targets; invalid ones fail individually so others can proceed.
    failures: list[tuple[str, str]] = []
    timeline_issues = check_timeline(all_segments)
    issue_by_segment: dict[str | None, list[dict]] = {}
    for issue in timeline_issues:
        issue_by_segment.setdefault(issue.get("segment_id"), []).append(issue)

    valid_targets: list[DialogueSegment] = []
    for seg in targets:
        problem = _segment_problem(seg, db, issue_by_segment.get(seg.id, []))
        if problem:
            seg.status = C.SEGMENT_FAILED
            seg.error_message = problem
            failures.append((seg.id, problem))
        else:
            valid_targets.append(seg)
    db.commit()

    total = len(targets)
    done_count = len(failures)
    total_for_progress = max(1, len(valid_targets))
    processed_valid = 0
    metas: list[dict] = []
    cache_hits = 0

    for idx, seg in enumerate(valid_targets):
        if _check_cancel(db, job):
            _finish_cancelled(db, job)
            return
        job.status = C.JOB_GENERATING
        job.current_segment_id = seg.id
        job.current_segment_index = idx
        job.current_step = f"生成中（{idx + 1}/{len(valid_targets)}）"
        job.progress = round(5.0 + (processed_valid / total_for_progress) * 80.0, 1)
        seg.status = C.SEGMENT_GENERATING
        seg.error_message = None
        db.commit()

        try:
            meta = _generate_one_segment(db, project, seg, settings, provider)
            seg.status = C.SEGMENT_READY
            seg.error_message = None
            if meta.get("cache_hit"):
                cache_hits += 1
            metas.append({"segment_id": seg.id, **meta})
        except AppError as exc:
            seg.status = C.SEGMENT_FAILED
            seg.error_message = exc.message
            failures.append((seg.id, exc.message))
            logger.warning("Segment %s failed (%s): %s", seg.id, exc.code, exc.message)
        except Exception:  # noqa: BLE001
            logger.exception("Segment %s failed with unexpected error", seg.id)
            seg.status = C.SEGMENT_FAILED
            seg.error_message = "片段生成失败，请重试或查看后端日志。"
            failures.append((seg.id, seg.error_message))
        processed_valid += 1
        done_count += 1
        job.progress = round(5.0 + (processed_valid / total_for_progress) * 80.0, 1)
        db.commit()

    # Final cancellation check before mixing.
    if _check_cancel(db, job):
        _finish_cancelled(db, job)
        return

    job.status = C.JOB_MIXING
    job.current_step = "混音中"
    job.current_segment_id = None
    job.progress = max(job.progress, 88.0)
    db.commit()

    db.expire_all()
    project = db.get(Project, job.project_id)
    all_segments = list(
        db.query(DialogueSegment).filter(DialogueSegment.project_id == project.id).order_by(DialogueSegment.sort_order).all()
    )
    mix_built = False
    mix_error: str | None = None
    all_ready = bool(all_segments) and all(s.status == C.SEGMENT_READY for s in all_segments)
    if all_ready and not failures:
        try:
            asset = build_project_mix(db, project, all_segments, settings)
            job.result_asset_id = asset.id
            mix_built = True
        except AppError as exc:
            mix_error = exc.message
            logger.warning("Project mix failed for job %s: %s", job.id, exc.message)
        except Exception:  # noqa: BLE001
            logger.exception("Project mix crashed for job %s", job.id)
            mix_error = "混音失败，请重试或查看后端日志。"
    elif all_ready and failures:
        # A failed target should not block successful segments; no final mix until failures are fixed.
        mix_built = False

    job.failed_segment_ids = [sid for sid, _ in failures]
    job.current_segment_id = None
    elapsed = time.perf_counter() - started
    job.metrics = {
        "provider": provider.name,
        "model": provider.model_id,
        "mode": "mock" if provider.is_mock else "real",
        "elapsed_seconds": round(elapsed, 3),
        "total_segments": total,
        "succeeded": total - len(failures),
        "failed": len(failures),
        "cache_hits": cache_hits,
        "mix_built": mix_built,
        "segments": metas,
    }

    if failures:
        # Error text uses the 1-based position in the original timeline for user clarity.
        index_by_id = {seg.id: i + 1 for i, seg in enumerate(all_segments)}
        parts = [f"第 {index_by_id.get(sid, '?')} 段：{msg}" for sid, msg in failures[:4]]
        more = f"；另有 {len(failures) - 4} 段失败" if len(failures) > 4 else ""
        prefix = f"{len(failures)} 个片段生成失败，其余成功片段已保留。" if total - len(failures) > 0 else "生成失败。"
        job.status = C.JOB_FAILED
        job.current_step = "失败"
        job.error_message = prefix + " " + "；".join(parts) + more
        job.finished_at = _now()
        db.commit()
        logger.info("Job %s finished with %d failure(s)", job.id, len(failures))
        return

    if mix_error:
        job.status = C.JOB_FAILED
        job.current_step = "失败"
        job.error_message = f"片段已生成，但混音失败：{mix_error}"
        job.finished_at = _now()
        db.commit()
        return

    job.status = C.JOB_COMPLETED
    job.progress = 100.0
    job.current_step = "已完成"
    job.finished_at = _now()
    if not mix_built:
        job.current_step = "已完成"
    db.commit()
    logger.info("Job %s completed in %.2fs (mix_built=%s, cache_hits=%d)", job.id, elapsed, mix_built, cache_hits)


def _segment_problem(seg: DialogueSegment, db: Session, issues: list[dict]) -> str | None:
    # Prefer the most specific, user-actionable message.
    if not (seg.text or "").strip():
        return "台词内容为空，请填写台词后再生成。"
    if not seg.voice_id:
        return "尚未选择音色，请先为该片段绑定音色。"
    voice = db.get(VoiceProfile, seg.voice_id)
    if voice is None:
        return "所选音色不存在或已被删除，请重新选择音色。"
    if seg.end_time <= seg.start_time + 1e-6:
        return "结束时间必须晚于开始时间，请调整时间范围。"
    for issue in issues:
        if issue["code"] in ("timeline_overlap", "time_range_invalid", "time_invalid"):
            return issue["message"]
    return None


def _generate_one_segment(
    db: Session,
    project: Project,
    seg: DialogueSegment,
    settings: Settings,
    provider: BaseTTSProvider,
) -> dict:
    voice = db.get(VoiceProfile, seg.voice_id)
    if voice is None:
        raise AppError(422, "voice_missing", "尚未选择音色，请先为该片段绑定音色。")
    ref_path = resolve_rel_path(voice.reference_audio_path, settings)
    if ref_path is None or not ref_path.is_file():
        raise AppError(422, "reference_audio_missing", "音色参考音频不存在，请重新创建该音色。")

    request = TTSRequest(
        text=seg.text,
        voice_id=voice.id,
        voice_name=voice.name,
        voice_type=voice.type,
        reference_audio_path=ref_path,
        reference_text=voice.reference_text or "",
        emotion=seg.emotion,
        speed=1.0,  # user speed is applied deterministically in the FFmpeg fit stage
    )
    dirs = ensure_project_dirs(project.id, settings)
    key = tts_cache.compute_cache_key(provider, request)
    cached = tts_cache.lookup_cache(settings, voice.id, key)
    raw_wav = dirs["work"] / f"{seg.id}_raw.wav"
    fit_work = dirs["work"] / f"{seg.id}_fitwork"
    fit_work.mkdir(parents=True, exist_ok=True)

    if cached is not None:
        shutil.copyfile(cached, raw_wav)
        provider_meta = {
            "provider": provider.name,
            "model": provider.model_id,
            "mode": "mock" if provider.is_mock else "real",
            "cache_hit": True,
        }
    else:
        result = provider.synthesize(request, raw_wav)
        tts_cache.store_cache(settings, voice.id, key, raw_wav)
        provider_meta = {
            "provider": result.provider,
            "model": result.model,
            "mode": "mock" if provider.is_mock else "real",
            "cache_hit": False,
            "load_seconds": result.load_seconds,
            "synth_seconds": result.synth_seconds,
            "rtf": result.rtf,
            "device": result.device,
            "provider_duration": result.duration,
        }

    target = float(seg.end_time - seg.start_time)
    output_wav = dirs["segments"] / f"{seg.id}.wav"
    tmp_output = dirs["work"] / f"{seg.id}_fitted.wav"
    fit_meta = fit_segment_audio(
        raw_wav,
        tmp_output,
        target_duration=target,
        user_speed=seg.speed,
        volume=seg.volume,
        allow_overrun=seg.allow_overrun,
        settings=settings,
        work_dir=fit_work,
    )
    shutil.move(str(tmp_output), str(output_wav))
    final_meta = {**provider_meta, **fit_meta}
    seg.generated_audio_path = to_rel_path(output_wav, settings)
    seg.actual_duration = fit_meta["actual_duration"]
    seg.generation_meta = final_meta
    # Clean transient fit files for this segment.
    for leftover in fit_work.glob("*"):
        remove_file_if_exists(leftover, settings)
    try:
        fit_work.rmdir()
    except OSError:
        pass
    return final_meta


def build_project_mix(db: Session, project: Project, segments: list[DialogueSegment], settings: Settings) -> AudioAsset:
    """Mix all ready segments onto the absolute timeline, preserving gaps, then normalize."""
    ready = [s for s in segments if s.status == C.SEGMENT_READY and s.generated_audio_path]
    if not ready:
        raise AppError(422, "nothing_to_mix", "没有可混音的已生成片段。")
    clips: list[tuple[Path, float, float, str]] = []
    for seg in ready:
        path = resolve_rel_path(seg.generated_audio_path, settings)
        if path is None or not path.is_file():
            raise AppError(422, "segment_audio_missing", "片段音频文件缺失，请重新生成对应片段。")
        clips.append((path, float(seg.start_time), float(seg.actual_duration or (seg.end_time - seg.start_time)), seg.id))
    total = max(float(s.end_time) for s in segments)
    if total <= 0:
        raise AppError(422, "invalid_total_duration", "项目总时长无效。")
    dirs = ensure_project_dirs(project.id, settings)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = dirs["mix"] / f"mix_{stamp}_{new_id()[:6]}.wav"
    mix_timeline(clips, total, out_path, settings, loudnorm=True)
    duration = _probe_duration(out_path, settings) or total
    asset = AudioAsset(
        id=new_id(),
        project_id=project.id,
        kind=C.ASSET_MIX,
        file_path=to_rel_path(out_path, settings),
        filename=f"mix_{stamp}.wav",
        format="wav",
        duration=round(duration, 3),
        file_size=out_path.stat().st_size,
        meta={"ai_generated": True, "segments": len(clips), "loudness_target_lufs": -16.0},
    )
    db.add(asset)
    project.latest_mix_asset_id = asset.id
    project.total_duration = round(total, 3)
    db.commit()
    db.refresh(asset)
    return asset


def _probe_duration(path: Path, settings: Settings) -> float:
    from .audio_processing import get_duration

    try:
        return get_duration(path, settings)
    except Exception:  # noqa: BLE001
        return 0.0
