"""Provider-agnostic TTS interface. Business code only talks to this abstraction."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TTSRequest:
    text: str
    voice_id: str
    voice_name: str
    voice_type: str
    reference_audio_path: Path | None
    reference_text: str
    emotion: str | None = "neutral"
    speed: float = 1.0


@dataclass
class TTSResult:
    audio_path: Path
    sample_rate: int
    duration: float
    provider: str
    model: str
    load_seconds: float = 0.0
    synth_seconds: float = 0.0
    rtf: float = 0.0
    device: str = "cpu"
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderHealth:
    name: str
    display_name: str
    ready: bool
    is_mock: bool
    loaded: bool
    message: str
    model: str = ""
    device: str = "unknown"
    details: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


class BaseTTSProvider(ABC):
    name: str = "base"
    display_name: str = "Base TTS"
    is_mock: bool = False
    model_id: str = "unknown"

    @abstractmethod
    def health(self) -> ProviderHealth:
        """Cheap readiness check; must not load heavy models."""

    @abstractmethod
    def synthesize(self, request: TTSRequest, output_path: Path) -> TTSResult:
        """Synthesize *neutral-speed* speech for `request.text` into output_path (WAV)."""
