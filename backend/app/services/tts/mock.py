"""MockTTSProvider: deterministic, speech-rhythm test tones. Never real human speech."""
from __future__ import annotations

import hashlib
import math
import re
import time
import zlib
from pathlib import Path

import numpy as np

from ...config import Settings
from ..audio_processing import write_wav_pcm16
from ..timing import (
    CJK_RE,
    ELLIPSIS_RE,
    HARD_PUNCT_RE,
    LATIN_WORD_RE,
    NUMBER_RE,
    SOFT_PUNCT_RE,
    estimate_speech_duration,
)
from .base import BaseTTSProvider, ProviderHealth, TTSRequest, TTSResult

SR = 24000
_TOKEN_RE = re.compile(
    rf"(?P<cjk>{CJK_RE.pattern})|(?P<latin>{LATIN_WORD_RE.pattern})|(?P<number>{NUMBER_RE.pattern})"
    rf"|(?P<ellipsis>{ELLIPSIS_RE.pattern})|(?P<soft>{SOFT_PUNCT_RE.pattern})|(?P<hard>{HARD_PUNCT_RE.pattern})"
)

_PRESET_PITCH = {
    "温和女声": 196.0,
    "清晰男声": 128.0,
    "年轻女声": 238.0,
    "沉稳男声": 96.0,
}


def mock_voice_pitch(voice_id: str, voice_name: str, voice_type: str) -> float:
    if voice_type == "preset" and voice_name in _PRESET_PITCH:
        return _PRESET_PITCH[voice_name]
    digest = zlib.crc32(f"{voice_id}:{voice_name}".encode("utf-8")) & 0xFFFFFFFF
    return 92.0 + (digest % 140)


def _syllable(
    duration: float,
    f0_start: float,
    f0_end: float,
    amplitude: float,
    brightness: float,
    rng: np.random.Generator,
    consonant: float = 0.0,
) -> np.ndarray:
    n = max(1, int(round(duration * SR)))
    t = np.arange(n, dtype=np.float64) / SR
    total = max(duration, 1e-3)
    # Smooth pitch glide plus a light vibrato; musically pleasant, clearly synthetic.
    contour = f0_start + (f0_end - f0_start) * np.clip(t / total, 0.0, 1.0)
    contour = contour * (1.0 + 0.004 * np.sin(2.0 * np.pi * 5.2 * t))
    phase = 2.0 * np.pi * np.cumsum(contour) / SR
    wave = np.zeros(n, dtype=np.float64)
    for harmonic in range(1, 9):
        amp = 1.0 / (harmonic ** (1.15 + brightness))
        wave += amp * np.sin(harmonic * phase + 0.13 * harmonic)
    if consonant > 0:
        noise = rng.standard_normal(n)
        # Cheap high-pass shaping for a soft consonant-like onset.
        noise = np.diff(noise, prepend=0.0)
        env_c = np.exp(-t / max(0.012, consonant))
        wave = wave * (1.0 - 0.35 * env_c) + 0.55 * noise * env_c * brightness
    attack = min(0.018, total * 0.25)
    release = min(0.040, total * 0.35)
    env = np.ones(n, dtype=np.float64)
    a_n = max(1, int(attack * SR))
    r_n = max(1, int(release * SR))
    env[:a_n] = np.linspace(0.0, 1.0, a_n)
    env[-r_n:] *= np.linspace(1.0, 0.0, r_n)
    wave *= env * amplitude
    return wave


def render_mock_audio(text: str, voice_id: str, voice_name: str, voice_type: str) -> tuple[np.ndarray, float]:
    """Render deterministic speech-rhythm tones whose duration matches the estimator."""
    pitch = mock_voice_pitch(voice_id, voice_name, voice_type)
    brightness = 0.55 + ((zlib.crc32(voice_id.encode("utf-8")) % 50) / 100.0)
    seed = int.from_bytes(hashlib.sha256(f"{voice_id}|{text}".encode("utf-8")).digest()[:8], "big")
    rng = np.random.default_rng(seed)
    estimated = max(0.55, estimate_speech_duration(text))
    chunks: list[np.ndarray] = []
    cursor = 0.0

    def add_silence(seconds: float) -> None:
        nonlocal cursor
        if seconds <= 0:
            return
        chunks.append(np.zeros(int(round(seconds * SR)), dtype=np.float64))
        cursor += seconds

    for match in _TOKEN_RE.finditer(text or ""):
        kind = match.lastgroup
        if kind == "cjk":
            dur = 1.0 / 4.2
            steps = ((ord(match.group(0)) * 2654435761) % 7 - 3) * 0.035
            f0a = pitch * (1.0 + steps + rng.uniform(-0.02, 0.02))
            f0b = f0a * (1.0 + rng.uniform(-0.06, 0.06))
            chunks.append(_syllable(dur * 0.94, f0a, f0b, 0.26, brightness, rng, consonant=0.04))
            add_silence(dur * 0.06)
        elif kind == "latin":
            dur = 0.36
            word = match.group(0).lower()
            sub = 2 if len(word) > 4 else 1
            for part in range(sub):
                f0a = pitch * rng.uniform(0.94, 1.08)
                f0b = f0a * rng.uniform(0.93, 1.06)
                chunks.append(_syllable(dur / sub * 0.9, f0a, f0b, 0.25, brightness, rng, consonant=0.05))
                add_silence(dur / sub * 0.1)
        elif kind == "number":
            dur = 0.16
            chunks.append(_syllable(dur * 0.9, pitch * 1.02, pitch * 0.98, 0.24, brightness, rng, consonant=0.03))
            add_silence(dur * 0.1)
        elif kind == "soft":
            add_silence(0.16)
        elif kind == "hard":
            add_silence(0.24)
        elif kind == "ellipsis":
            add_silence(0.18)

    if not chunks:
        chunks.append(_syllable(0.28, pitch, pitch * 0.96, 0.25, brightness, rng))
        add_silence(0.27)

    audio = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float64)
    total_samples = int(round(estimated * SR))
    if len(audio) < total_samples:
        audio = np.concatenate([audio, np.zeros(total_samples - len(audio), dtype=np.float64)])
    else:
        audio = audio[:total_samples]
    # Gentle fade to avoid clicks at the boundaries.
    fade = min(int(0.008 * SR), len(audio) // 2)
    if fade > 0:
        audio[:fade] *= np.linspace(0.0, 1.0, fade)
        audio[-fade:] *= np.linspace(1.0, 0.0, fade)
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    if peak > 0.72:
        audio = audio * (0.72 / peak)
    return audio.astype(np.float32), estimated


class MockTTSProvider(BaseTTSProvider):
    name = "mock"
    display_name = "Mock 测试音（非真实人声）"
    is_mock = True
    model_id = "mock-speech-tone-v1"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def health(self) -> ProviderHealth:
        return ProviderHealth(
            name=self.name,
            display_name=self.display_name,
            ready=True,
            is_mock=True,
            loaded=True,
            message="Mock 模式：仅生成节奏化测试音，用于跑通完整流程，不代表真实模型推理。",
            model=self.model_id,
            device="cpu",
            details={"delay_seconds": self.settings.mock_delay_seconds},
            warnings=["当前使用 Mock 测试音 Provider：生成结果不是真实人声，请切换到 cosyvoice3 进行真实音色克隆。"],
        )

    def synthesize(self, request: TTSRequest, output_path: Path) -> TTSResult:
        if self.settings.mock_delay_seconds > 0:
            time.sleep(self.settings.mock_delay_seconds)
        start = time.perf_counter()
        audio, duration = render_mock_audio(
            request.text, request.voice_id, request.voice_name, request.voice_type
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        write_wav_pcm16(output_path, audio, SR)
        elapsed = time.perf_counter() - start
        return TTSResult(
            audio_path=output_path,
            sample_rate=SR,
            duration=round(len(audio) / SR, 3),
            provider=self.name,
            model=self.model_id,
            load_seconds=0.0,
            synth_seconds=round(elapsed, 4),
            rtf=round(elapsed / max(duration, 1e-6), 4),
            device="cpu",
            extras={"mock": True, "estimated_duration": duration},
        )
