"""Shared helpers for backend tests."""
from __future__ import annotations

import subprocess
import time
import wave
from pathlib import Path

import numpy as np

from app.config import Settings
from app.services.audio_processing import resolve_ffmpeg

TERMINAL_JOB_STATUSES = {"completed", "failed", "cancelled"}


def base_settings() -> Settings:
    """Settings used only for tool discovery inside tests."""
    return Settings(_env_file=None)


def ffmpeg_binary() -> Path | None:
    return resolve_ffmpeg(base_settings())


def require_ffmpeg() -> Path:
    path = ffmpeg_binary()
    if path is None:
        import pytest

        pytest.skip("FFmpeg is not available in this environment")
    return path


def make_media(
    path: Path,
    seconds: float = 10.0,
    fmt: str | None = None,
    freq: float = 220.0,
    edge_silence: float = 0.8,
) -> Path:
    """Create a real audio file with optional silence at both edges (so VAD sees a voice).

    A pure continuous tone has no quiet frames, which energy-based VAD correctly treats
    as non-speech; real recordings always contain pauses, so tests mirror that.
    """
    fmt = (fmt or path.suffix.lstrip(".")).lower()
    path.parent.mkdir(parents=True, exist_ok=True)
    edge = max(0.0, min(edge_silence, seconds / 3.0))
    body = max(0.1, seconds - 2 * edge)
    src_wav = path.with_name(path.stem + "_src.wav")
    write_tone_wav(src_wav, body, freq=freq, amplitude=0.35, sample_rate=24000, lead_silence=edge, tail_silence=edge)
    if fmt == "wav":
        src_wav.replace(path)
        return path
    ffmpeg = require_ffmpeg()
    args = [str(ffmpeg), "-hide_banner", "-nostdin", "-y", "-i", str(src_wav), "-ar", "44100"]
    if fmt == "mp3":
        args += ["-ac", "1", "-c:a", "libmp3lame", "-b:a", "96k"]
    elif fmt == "m4a":
        args += ["-ac", "1", "-c:a", "aac", "-b:a", "96k"]
    else:
        src_wav.unlink(missing_ok=True)
        raise ValueError(f"unsupported test format: {fmt}")
    args.append(str(path))
    proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
    src_wav.unlink(missing_ok=True)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-800:]
    return path


def write_tone_wav(
    path: Path,
    seconds: float,
    freq: float = 220.0,
    amplitude: float = 0.35,
    sample_rate: int = 24000,
    lead_silence: float = 0.0,
    tail_silence: float = 0.0,
) -> Path:
    """Write a PCM16 mono WAV using only numpy + wave (no FFmpeg needed)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = int(round(seconds * sample_rate))
    t = np.arange(body, dtype=np.float64) / sample_rate
    tone = amplitude * np.sin(2.0 * np.pi * freq * t) if amplitude > 0 else np.zeros(body)
    lead = np.zeros(int(round(lead_silence * sample_rate)))
    tail = np.zeros(int(round(tail_silence * sample_rate)))
    samples = np.concatenate([lead, tone, tail])
    pcm = np.clip(samples, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return path


def create_project(client, name: str = "测试项目", description: str = "") -> dict:
    resp = client.post("/api/projects", json={"name": name, "description": description})
    assert resp.status_code == 201, resp.text
    return resp.json()


def list_voices(client) -> list[dict]:
    resp = client.get("/api/voices")
    assert resp.status_code == 200, resp.text
    return resp.json()


def voice_named(client, name: str) -> dict:
    for voice in list_voices(client):
        if voice["name"] == name:
            return voice
    raise AssertionError(f"voice not found: {name}")


def wait_job(client, job_id: str, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in TERMINAL_JOB_STATUSES:
            return last
        time.sleep(0.12)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s; last status={last and last.get('status')}")


def get_project(client, project_id: str) -> dict:
    resp = client.get(f"/api/projects/{project_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def assert_error(resp, expected_status: int, expected_code: str | None = None) -> dict:
    assert resp.status_code == expected_status, f"expected {expected_status}, got {resp.status_code}: {resp.text}"
    payload = resp.json()
    assert "error" in payload, payload
    err = payload["error"]
    assert isinstance(err.get("code"), str) and err["code"], err
    assert isinstance(err.get("message"), str) and err["message"], err
    if expected_code:
        assert err["code"] == expected_code, err
    return err
