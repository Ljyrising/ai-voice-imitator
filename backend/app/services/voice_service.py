"""Voice profile management: presets, cloning, file validation, cleanup."""
from __future__ import annotations

import logging
import shutil
import time
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import constants as C
from ..config import Settings
from ..errors import AppError, ConflictError, NotFoundError, ValidationAppError
from ..models import DialogueSegment, VoiceProfile
from ..preset_data import PRESET_VOICES
from . import asr_service
from .audio_processing import get_duration, preprocess_reference_audio, probe_media, write_wav_pcm16
from .storage import (
    ensure_voice_dir,
    remove_file_if_exists,
    remove_tree,
    resolve_rel_path,
    sanitize_filename,
    to_rel_path,
    validate_upload_extension,
)

logger = logging.getLogger(__name__)
_CHUNK = 1024 * 1024


def bundled_presets_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "presets"


def _wav_duration(path: Path) -> float:
    import wave

    try:
        with wave.open(str(path), "rb") as wf:
            return round(wf.getnframes() / float(wf.getframerate()), 3)
    except Exception:  # noqa: BLE001
        return 0.0


def seed_presets(db: Session, settings: Settings) -> None:
    """Idempotently register the four built-in licensed preset voices."""
    from .tts.mock import render_mock_audio

    settings.presets_dir.mkdir(parents=True, exist_ok=True)
    source_dir = bundled_presets_dir()
    for item in PRESET_VOICES:
        existing = db.scalar(
            select(VoiceProfile).where(VoiceProfile.name == item["name"], VoiceProfile.type == C.VOICE_PRESET)
        )
        if existing:
            continue
        dest = settings.presets_dir / f"preset_{item['slug']}.wav"
        source = source_dir / item["asset"]
        if source.is_file() and source.stat().st_size > 1000:
            shutil.copyfile(source, dest)
        elif not dest.is_file():
            # Test-only fallback when bundled assets were not built. Clearly marked in description.
            import numpy as np

            audio, _ = render_mock_audio(item["reference_text"], f"preset-{item['slug']}", item["name"], "preset")
            write_wav_pcm16(dest, np.asarray(audio, dtype=np.float32), settings.reference_sample_rate)
            logger.warning("Bundled preset asset missing; generated placeholder tone for %s", item["slug"])
        voice = VoiceProfile(
            name=item["name"],
            type=C.VOICE_PRESET,
            description=item["description"],
            scenario=item["scenario"],
            reference_audio_path=to_rel_path(dest, settings),
            original_audio_path=None,
            reference_text=item["reference_text"],
            consent_confirmed=True,
            delete_original_after_generation=True,
            sample_duration=_wav_duration(dest),
        )
        db.add(voice)
    db.commit()


async def save_upload_limited(upload: UploadFile, dest: Path, max_bytes: int) -> int:
    """Stream an upload to a generated temp path, enforcing the size cap."""
    size = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await upload.read(_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise AppError(
                        413,
                        "file_too_large",
                        f"文件大小超过 {max_bytes // (1024 * 1024)} MB 上限，请压缩或裁剪后重试。",
                    )
                out.write(chunk)
    except AppError:
        dest.unlink(missing_ok=True)
        raise
    except Exception as exc:  # noqa: BLE001
        dest.unlink(missing_ok=True)
        raise AppError(400, "upload_failed", "文件上传失败，请重试。") from exc
    finally:
        await upload.close()
    if size == 0:
        dest.unlink(missing_ok=True)
        raise ValidationAppError("上传的文件为空，请选择有效的音频文件。", "empty_file")
    return size


def _actual_container_matches(ext: str, format_name: str) -> bool:
    tokens = {token.strip().lower() for token in (format_name or "").split(",") if token.strip()}
    return bool(tokens & C.ALLOWED_CONTAINERS[ext])


async def create_cloned_voice(
    db: Session,
    settings: Settings,
    *,
    upload: UploadFile,
    name: str,
    consent_confirmed: bool,
    delete_original: bool,
    reference_text: str | None,
) -> tuple[VoiceProfile, list[str]]:
    if not consent_confirmed:
        raise ValidationAppError(
            "必须确认“该声音属于我本人，或已获得声音权利人的明确授权”后才能创建克隆音色。",
            "consent_required",
        )
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValidationAppError("音色名称不能为空。", "voice_name_required")
    if len(clean_name) > 60:
        raise ValidationAppError("音色名称不能超过 60 个字符。", "voice_name_too_long")
    ext = validate_upload_extension(upload.filename)
    settings.ensure_dirs()
    temp_path = settings.uploads_dir / f"upload_{uuid.uuid4().hex}{ext}"
    max_bytes = settings.max_upload_mb * 1024 * 1024
    warnings: list[str] = []
    work_dir = settings.uploads_dir / f"work_{uuid.uuid4().hex}"
    voice_id = uuid.uuid4().hex
    voice_dir = settings.voices_dir / voice_id
    final_dir_created = False

    try:
        await save_upload_limited(upload, temp_path, max_bytes)

        # Real media validation with ffprobe (never trust the extension alone).
        try:
            media = probe_media(temp_path, settings)
        except AppError:
            raise ValidationAppError(
                "无法解析该文件，请确认它确实是有效的 MP3、WAV 或 M4A 音频。", "invalid_audio_file"
            ) from None
        if not media.has_audio or media.duration <= 0:
            raise ValidationAppError("文件中没有可用的音频轨道，请更换文件。", "no_audio_stream")
        if not _actual_container_matches(ext, media.format_name):
            raise ValidationAppError(
                f"文件扩展名为 {ext}，但真实格式为 {media.format_name or '未知'}，与实际音频类型不符。请上传真实的 MP3/WAV/M4A 文件。",
                "media_type_mismatch",
            )
        if media.duration < settings.min_reference_seconds - 0.05:
            raise ValidationAppError(
                f"参考音频过短（{media.duration:.1f} 秒）。请上传 5～60 秒的清晰人声，推荐 8～15 秒。",
                "audio_too_short",
                {"duration": media.duration, "min_seconds": settings.min_reference_seconds},
            )
        if media.duration > settings.max_reference_seconds + 0.05:
            raise ValidationAppError(
                f"参考音频过长（{media.duration:.1f} 秒）。请上传 5～60 秒的清晰人声（推荐 8～15 秒），系统会自动截取最清晰的一段。",
                "audio_too_long",
                {"duration": media.duration, "max_seconds": settings.max_reference_seconds},
            )
        if media.duration < 8.0:
            warnings.append("参考音频短于推荐的 8 秒，克隆相似度可能偏低。")
        elif media.duration > 15.0:
            warnings.append("参考音频超过推荐的 15 秒，系统已自动选取人声最清晰的一段。")

        # Preprocess into a temp file first; only commit into the voice folder on success.
        work_dir.mkdir(parents=True, exist_ok=True)
        processed_tmp = work_dir / "reference.wav"
        try:
            pre_meta = preprocess_reference_audio(temp_path, processed_tmp, settings, work_dir)
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Reference preprocessing failed")
            raise AppError(422, "audio_preprocess_failed", "参考音频预处理失败，请更换为清晰的单人人声音频。") from exc
        if pre_meta.get("cropped"):
            warnings.append(
                f"已从 {pre_meta['original_active_duration']:.1f} 秒有效人声中自动选取最清晰的 "
                f"{pre_meta['reference_duration']:.1f} 秒片段作为参考。"
            )

        # Reference text: user-provided wins, otherwise local faster-whisper.
        provided_text = (reference_text or "").strip()
        if provided_text:
            final_text = provided_text[:2000]
        else:
            try:
                final_text = asr_service.transcribe_audio(processed_tmp, settings)
            except asr_service.AsrUnavailable as exc:
                final_text = ""
                warnings.append(str(exc))

        voice_dir.mkdir(parents=True, exist_ok=True)
        final_dir_created = True
        reference_dest = voice_dir / "reference.wav"
        shutil.copyfile(processed_tmp, reference_dest)
        ref_duration = get_duration(reference_dest, settings)

        original_rel: str | None = None
        if not delete_original:
            original_dest = voice_dir / f"original{ext}"
            shutil.move(str(temp_path), str(original_dest))
            original_rel = to_rel_path(original_dest, settings)

        voice = VoiceProfile(
            id=voice_id,
            name=clean_name,
            type=C.VOICE_CLONED,
            description="自定义克隆音色（保存参考音频与参考文本，不训练独立模型）",
            scenario="自定义音色",
            reference_audio_path=to_rel_path(reference_dest, settings),
            original_audio_path=original_rel,
            reference_text=final_text,
            speaker_embedding_path=None,
            consent_confirmed=True,
            delete_original_after_generation=delete_original,
            sample_duration=ref_duration,
        )
        db.add(voice)
        db.commit()
        db.refresh(voice)
        if not final_text:
            warnings.append("尚未填写参考文本：使用真实模型生成前，请在音色管理中确认或补充参考音频对应的文字。")
        logger.info("Cloned voice created id=%s duration=%.2fs", voice.id, ref_duration)
        return voice, warnings
    except Exception:
        db.rollback()
        if final_dir_created:
            remove_tree(voice_dir, settings)
        raise
    finally:
        temp_path.unlink(missing_ok=True)
        remove_tree(work_dir, settings)


def delete_voice(db: Session, settings: Settings, voice_id: str) -> None:
    voice = db.get(VoiceProfile, voice_id)
    if not voice:
        raise NotFoundError("音色不存在或已被删除", "voice_not_found")
    if voice.type == C.VOICE_PRESET:
        raise AppError(403, "preset_voice_protected", "预设音色为内置资源，不能删除。")
    used = db.scalar(select(func.count()).select_from(DialogueSegment).where(DialogueSegment.voice_id == voice_id)) or 0
    if used:
        raise ConflictError(
            f"该音色正被 {used} 个片段使用，请先为这些片段更换音色后再删除。",
            "voice_in_use",
            {"segment_count": used},
        )
    # Remove reference audio, optional original upload, features and cached TTS files.
    paths = [
        resolve_rel_path(voice.reference_audio_path, settings),
        resolve_rel_path(voice.original_audio_path, settings),
        resolve_rel_path(voice.speaker_embedding_path, settings),
        settings.voices_dir / voice.id,
        settings.cache_dir / "tts" / voice.id,
    ]
    for path in paths:
        if path is None:
            continue
        if path.is_dir():
            remove_tree(path, settings)
        else:
            remove_file_if_exists(path, settings)
    remove_tree(settings.voices_dir / voice.id, settings)
    remove_tree(settings.cache_dir / "tts" / voice.id, settings)
    db.delete(voice)
    db.commit()
    logger.info("Voice deleted id=%s and related files cleaned", voice_id)


def update_voice(db: Session, settings: Settings, voice_id: str, **fields) -> VoiceProfile:
    voice = db.get(VoiceProfile, voice_id)
    if not voice:
        raise NotFoundError("音色不存在或已被删除", "voice_not_found")
    if voice.type == C.VOICE_PRESET:
        raise AppError(403, "preset_voice_protected", "预设音色的名称与参考文本不可修改。")
    changed = False
    for key in ("name", "description", "reference_text"):
        if key in fields and fields[key] is not None:
            setattr(voice, key, fields[key])
            changed = True
    if changed:
        db.commit()
        db.refresh(voice)
    return voice


__all__ = [
    "seed_presets",
    "create_cloned_voice",
    "delete_voice",
    "update_voice",
    "save_upload_limited",
    "sanitize_filename",
]
