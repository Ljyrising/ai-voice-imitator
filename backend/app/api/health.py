"""Health and maintenance endpoints."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import constants as C
from ..config import Settings
from ..models import VoiceProfile
from ..schemas import CleanupResponse, HealthOut
from ..services import asr_service
from ..services.audio_processing import resolve_ffmpeg, resolve_ffprobe, tool_version
from ..services.cleanup_service import cleanup_temp_files
from ..services.tts import get_provider
from ..services.tts.base import ProviderHealth
from .deps import get_db, get_settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["system"])

_gpu_lock = threading.Lock()
_gpu_cache: dict | None = None


def _gpu_info() -> dict:
    global _gpu_cache
    with _gpu_lock:
        if _gpu_cache is not None:
            return _gpu_cache
        info: dict = {
            "available": False,
            "name": None,
            "memory_total_mb": None,
            "torch_version": None,
            "cuda_version": None,
            "message": "",
        }
        try:
            import torch  # type: ignore

            info["torch_version"] = getattr(torch, "__version__", None)
            info["cuda_version"] = getattr(torch.version, "cuda", None)
            if torch.cuda.is_available():
                props = torch.cuda.get_device_properties(0)
                info.update(
                    {
                        "available": True,
                        "name": props.name,
                        "memory_total_mb": int(props.total_memory / (1024 * 1024)),
                        "message": "CUDA GPU 可用",
                    }
                )
            else:
                info["message"] = "未检测到可用 CUDA GPU，将使用 CPU 推理（速度可能较慢）"
        except Exception as exc:  # noqa: BLE001
            info["message"] = f"PyTorch 不可用：{type(exc).__name__}"
        _gpu_cache = info
        return info


def _redis_info(settings: Settings) -> dict:
    info = {"configured": bool(settings.redis_url), "available": False, "message": ""}
    if not settings.redis_url:
        info["message"] = "未配置 Redis，使用进程内异步任务执行器（本地开发模式）"
        return info
    try:
        import redis

        client = redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=0.6, socket_timeout=0.6, socket_keepalive=False
        )
        client.ping()
        client.close()
        info["available"] = True
        info["message"] = "Redis 连接正常"
    except Exception as exc:  # noqa: BLE001
        info["available"] = False
        info["message"] = f"Redis 不可用：{type(exc).__name__}"
    return info


@router.get("/health", response_model=HealthOut, summary="健康检查：模型、FFmpeg、Redis、GPU 状态")
def health(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    provider = get_provider(settings)
    ph: ProviderHealth = provider.health()
    ffmpeg_path = resolve_ffmpeg(settings)
    ffprobe_path = resolve_ffprobe(settings)
    ffmpeg_ver = tool_version(ffmpeg_path)
    ffprobe_ver = tool_version(ffprobe_path)
    ffmpeg_info = {"available": bool(ffmpeg_path and ffmpeg_ver), "version": ffmpeg_ver or None}
    ffprobe_info = {"available": bool(ffprobe_path and ffprobe_ver), "version": ffprobe_ver or None}
    redis_info = _redis_info(settings)
    gpu_info = _gpu_info()
    asr_info = asr_service.asr_status(settings)

    warnings: list[str] = list(ph.warnings)
    if not ffmpeg_info["available"]:
        warnings.append("FFmpeg 不可用：无法生成、混音或导出音频。")
    if not ffprobe_info["available"]:
        warnings.append("ffprobe 不可用：无法校验上传音频。")
    if settings.task_backend == "rq" and not redis_info["available"]:
        warnings.append("TASK_BACKEND=rq 但 Redis 不可用，任务无法入队。")
    if not ph.is_mock and ph.ready and not gpu_info["available"]:
        warnings.append("当前使用 CPU 运行真实模型，生成速度可能较慢。")
    if ph.is_mock:
        # Make Mock explicit at the top of every health payload.
        warnings.insert(0, "当前为 Mock 测试音模式：输出不是真实人声；接入 CosyVoice 3 后方可进行真实音色克隆。")

    try:
        preset_count = int(
            db.query(func.count()).select_from(VoiceProfile).filter(VoiceProfile.type == C.VOICE_PRESET).scalar()
            or 0
        )
    except Exception:  # noqa: BLE001
        preset_count = 0

    ok = bool(ph.ready and ffmpeg_info["available"] and ffprobe_info["available"])
    if settings.task_backend == "rq" and not redis_info["available"]:
        ok = False
    return HealthOut(
        status="ok" if ok else "degraded",
        app=settings.app_name,
        version=settings.app_version,
        provider=ph.name,
        provider_name=ph.display_name,
        provider_ready=ph.ready,
        is_mock=ph.is_mock,
        model_loaded=ph.loaded,
        ffmpeg=ffmpeg_info,
        ffprobe=ffprobe_info,
        redis=redis_info,
        gpu=gpu_info,
        asr=asr_info,
        task_backend=settings.task_backend,
        warnings=warnings,
        capabilities={
            "mock": ph.is_mock,
            "real_voice_clone": bool(ph.ready and not ph.is_mock),
            "export_formats": ["mp3", "wav", "srt"],
            "preset_voice_count": preset_count,
            "max_upload_mb": settings.max_upload_mb,
            "speed_range": [settings.speed_min, settings.speed_max],
            "atempo_range": [settings.atempo_min, settings.atempo_max],
        },
        timestamp=datetime.now(timezone.utc),
    )


@router.post("/maintenance/cleanup", response_model=CleanupResponse, summary="清理过期的临时文件")
def cleanup(settings: Settings = Depends(get_settings)):
    return cleanup_temp_files(settings)
