"""Provider registry: the only place business code obtains a TTS provider."""
from __future__ import annotations

import threading

from ...config import Settings
from .base import BaseTTSProvider
from .cosyvoice import CosyVoice3Provider
from .gpt_sovits import GPTSoVITSProvider
from .mock import MockTTSProvider

_lock = threading.Lock()
_cache: dict[tuple, BaseTTSProvider] = {}


def _cache_key(settings: Settings) -> tuple:
    return (
        settings.tts_provider,
        str(settings.cosyvoice_repo_dir),
        str(settings.cosyvoice_model_dir),
        settings.cosyvoice_fp16,
        settings.cosyvoice_load_jit,
        settings.gpt_sovits_url,
        settings.mock_delay_seconds,
    )


def get_provider(settings: Settings) -> BaseTTSProvider:
    key = _cache_key(settings)
    with _lock:
        provider = _cache.get(key)
        if provider is not None:
            return provider
        if settings.tts_provider == "mock":
            provider = MockTTSProvider(settings)
        elif settings.tts_provider == "cosyvoice3":
            provider = CosyVoice3Provider(settings)
        elif settings.tts_provider == "gpt_sovits":
            provider = GPTSoVITSProvider(settings)
        else:  # pragma: no cover - guarded by Settings Literal
            raise ValueError(f"Unknown TTS provider: {settings.tts_provider}")
        _cache[key] = provider
        return provider


def reset_provider_cache() -> None:
    with _lock:
        _cache.clear()
