"""Optional faster-whisper ASR used to recognize reference text after upload."""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from ..config import Settings
from ..errors import AppError

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_models: dict[tuple, object] = {}


class AsrUnavailable(Exception):
    """ASR is disabled or the local model could not be loaded."""


def asr_status(settings: Settings) -> dict:
    loaded = any(key[0] == settings.asr_model for key in _models)
    available = False
    try:
        import faster_whisper  # noqa: F401

        available = bool(settings.asr_enabled)
    except Exception:  # pragma: no cover - optional dependency
        available = False
    if not settings.asr_enabled:
        message = "ASR 已禁用，创建克隆音色后请手动填写参考文本"
    elif available:
        message = "faster-whisper 可用，首次识别时会加载/下载模型"
    else:
        message = "faster-whisper 未安装，创建克隆音色后需手动填写参考文本"
    return {
        "enabled": bool(settings.asr_enabled),
        "available": available,
        "model": settings.asr_model,
        "device": settings.asr_device,
        "compute_type": settings.asr_compute_type,
        "loaded": loaded,
        "message": message,
    }


def _get_model(settings: Settings):
    key = (settings.asr_model, settings.asr_device, settings.asr_compute_type, settings.hf_endpoint)
    with _lock:
        if key in _models:
            return _models[key]
        if not settings.asr_enabled:
            raise AsrUnavailable("自动语音识别已禁用，请手动填写参考文本。")
        if settings.hf_endpoint:
            os.environ.setdefault("HF_ENDPOINT", settings.hf_endpoint)
        try:
            from faster_whisper import WhisperModel

            model = WhisperModel(
                settings.asr_model,
                device=settings.asr_device,
                compute_type=settings.asr_compute_type,
                download_root=str(settings.models_dir / "asr"),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("faster-whisper model unavailable: %s", type(exc).__name__)
            raise AsrUnavailable(
                "参考文本自动识别不可用（模型尚未下载或识别引擎加载失败）。"
            ) from exc
        _models[key] = model
        return model


def transcribe_audio(audio_path: Path, settings: Settings) -> str:
    """Recognize speech; raises AsrUnavailable with a user-readable reason."""
    model = _get_model(settings)
    try:
        segments, _info = model.transcribe(
            str(audio_path),
            language=settings.asr_language or None,
            vad_filter=True,
            beam_size=5,
            condition_on_previous_text=False,
        )
        text = "".join(segment.text for segment in segments).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("ASR transcription failed: %s", type(exc).__name__)
        raise AsrUnavailable("参考文本自动识别失败，请手动填写参考音频对应的文字。") from exc
    if not text:
        raise AsrUnavailable("未能从参考音频中识别出文字，请手动填写对应文本。")
    return text


def reset_asr_cache() -> None:
    with _lock:
        _models.clear()


__all__ = ["AsrUnavailable", "asr_status", "transcribe_audio", "reset_asr_cache", "AppError"]
