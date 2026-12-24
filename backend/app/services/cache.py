"""Content-addressed cache for raw TTS output (before timing fit)."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from ..config import Settings
from .tts.base import BaseTTSProvider, TTSRequest


def _file_sha256(path: Path | None) -> str:
    if path is None or not path.is_file():
        return "no-reference"
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compute_cache_key(provider: BaseTTSProvider, request: TTSRequest) -> str:
    payload = {
        "v": 1,
        "provider": provider.name,
        "model": provider.model_id,
        "voice_id": request.voice_id,
        "voice_type": request.voice_type,
        "reference_hash": _file_sha256(request.reference_audio_path),
        "reference_text": request.reference_text or "",
        "text": " ".join((request.text or "").split()),
        "emotion": request.emotion or "neutral",
        "speed": 1.0,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def cache_path(settings: Settings, voice_id: str, key: str) -> Path:
    return settings.cache_dir / "tts" / voice_id / f"{key}.wav"


def lookup_cache(settings: Settings, voice_id: str, key: str) -> Path | None:
    path = cache_path(settings, voice_id, key)
    if path.is_file() and path.stat().st_size > 1024:
        return path
    return None


def store_cache(settings: Settings, voice_id: str, key: str, raw_wav: Path) -> Path:
    dest = cache_path(settings, voice_id, key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    shutil.copyfile(raw_wav, tmp)
    tmp.replace(dest)
    return dest


def clear_voice_cache(settings: Settings, voice_id: str) -> None:
    shutil.rmtree(settings.cache_dir / "tts" / voice_id, ignore_errors=True)
