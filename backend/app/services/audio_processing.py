"""FFmpeg / ffprobe audio pipeline: probing, VAD, fitting, mixing, loudness, encoding."""
from __future__ import annotations

import json
import logging
import math
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

from ..config import PROJECT_ROOT, Settings
from ..constants import AI_AUDIO_MARKER, EXPORT_SAMPLE_RATE
from ..errors import AppError, ValidationAppError
from .storage import remove_file_if_exists
from .timing import allowed_overrun_for, format_srt_time, tolerance_for

logger = logging.getLogger(__name__)

_TARGET_LUFS = -16.0
_TRUE_PEAK = -1.5
_LRA = 11.0


class AudioProcessingError(AppError):
    def __init__(self, message: str, code: str = "audio_processing_failed", details: Any | None = None) -> None:
        super().__init__(422, code, message, details)


class AudioFitError(AppError):
    def __init__(self, message: str, details: dict | None = None) -> None:
        super().__init__(422, "audio_fit_failed", message, details)


@dataclass
class MediaInfo:
    format_name: str
    duration: float
    size: int
    bit_rate: int | None
    audio_codec: str | None
    sample_rate: int | None
    channels: int | None
    has_audio: bool


# --------------------------------------------------------------------------- tool resolution
def resolve_ffmpeg(settings: Settings) -> Path | None:
    candidates: list[Path] = []
    if settings.ffmpeg_binary:
        candidates.append(Path(settings.ffmpeg_binary).expanduser())
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(Path(found))
    for base in (PROJECT_ROOT / "tools", PROJECT_ROOT / "backend" / "tools"):
        if base.is_dir():
            candidates.extend(sorted(base.glob("ffmpeg*/bin/ffmpeg.exe")))
            candidates.append(base / "ffmpeg" / "bin" / "ffmpeg.exe")
            candidates.extend(sorted(base.glob("ffmpeg*/bin/ffmpeg")))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def resolve_ffprobe(settings: Settings) -> Path | None:
    candidates: list[Path] = []
    if settings.ffprobe_binary:
        candidates.append(Path(settings.ffprobe_binary).expanduser())
    found = shutil.which("ffprobe")
    if found:
        candidates.append(Path(found))
    ffmpeg = resolve_ffmpeg(settings)
    if ffmpeg is not None:
        sibling = ffmpeg.with_name("ffprobe.exe" if ffmpeg.suffix.lower() == ".exe" else "ffprobe")
        candidates.append(sibling)
    for base in (PROJECT_ROOT / "tools", PROJECT_ROOT / "backend" / "tools"):
        if base.is_dir():
            candidates.extend(sorted(base.glob("ffmpeg*/bin/ffprobe.exe")))
            candidates.append(base / "ffmpeg" / "bin" / "ffprobe.exe")
            candidates.extend(sorted(base.glob("ffmpeg*/bin/ffprobe")))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def _require_ffmpeg(settings: Settings) -> Path:
    path = resolve_ffmpeg(settings)
    if path is None:
        raise AppError(
            503,
            "ffmpeg_missing",
            "未找到 FFmpeg。请安装 FFmpeg 并加入 PATH，或设置环境变量 FFMPEG_BINARY 指向 ffmpeg 可执行文件。",
        )
    return path


def _require_ffprobe(settings: Settings) -> Path:
    path = resolve_ffprobe(settings)
    if path is None:
        raise AppError(
            503,
            "ffprobe_missing",
            "未找到 ffprobe。请安装 FFmpeg 并加入 PATH，或设置环境变量 FFPROBE_BINARY。",
        )
    return path


def _run(args: Sequence[str | Path], timeout: int = 120) -> subprocess.CompletedProcess:
    cmd = [str(a) for a in args]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioProcessingError("音频处理超时，请尝试缩短音频或降低并发", "audio_timeout") from exc
    except OSError as exc:
        raise AudioProcessingError("无法启动 FFmpeg，请检查安装与路径配置", "ffmpeg_launch_failed") from exc
    return subprocess.CompletedProcess(
        cmd,
        proc.returncode,
        proc.stdout.decode("utf-8", errors="replace"),
        proc.stderr.decode("utf-8", errors="replace"),
    )


def _run_ffmpeg(args: Sequence[str | Path], settings: Settings, what: str = "音频处理") -> subprocess.CompletedProcess:
    proc = _run([_require_ffmpeg(settings), "-hide_banner", "-nostdin", "-y", *args], settings.ffmpeg_timeout_seconds)
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-8:]
        logger.warning("%s failed: rc=%s | %s", what, proc.returncode, " / ".join(tail)[:800])
        raise AudioProcessingError(f"{what}失败，请检查音频文件是否完整", "ffmpeg_failed")
    return proc


def tool_version(tool_path: Path | None) -> str | None:
    if tool_path is None:
        return None
    try:
        proc = subprocess.run(
            [str(tool_path), "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return proc.stdout.decode("utf-8", errors="replace").splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


# --------------------------------------------------------------------------- probing
def probe_media(path: Path, settings: Settings) -> MediaInfo:
    ffprobe = _require_ffprobe(settings)
    proc = _run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=30,
    )
    if proc.returncode != 0:
        raise ValidationAppError("无法解析该音频文件，请确认文件未损坏且为有效的 MP3/WAV/M4A", "invalid_audio_file")
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ValidationAppError("无法解析该音频文件，请确认文件未损坏", "invalid_audio_file") from exc

    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = 0.0
    for raw in (fmt.get("duration"), (audio_stream or {}).get("duration")):
        try:
            value = float(raw)
            if math.isfinite(value) and value > 0:
                duration = value
                break
        except (TypeError, ValueError):
            continue
    try:
        size = int(fmt.get("size") or path.stat().st_size)
    except (TypeError, ValueError, OSError):
        size = 0
    bit_rate = None
    try:
        if fmt.get("bit_rate"):
            bit_rate = int(fmt["bit_rate"])
    except (TypeError, ValueError):
        pass
    sample_rate = None
    channels = None
    if audio_stream:
        try:
            sample_rate = int(audio_stream.get("sample_rate"))
        except (TypeError, ValueError):
            sample_rate = None
        try:
            channels = int(audio_stream.get("channels"))
        except (TypeError, ValueError):
            channels = None
    return MediaInfo(
        format_name=str(fmt.get("format_name") or ""),
        duration=round(duration, 4),
        size=size,
        bit_rate=bit_rate,
        audio_codec=(audio_stream or {}).get("codec_name"),
        sample_rate=sample_rate,
        channels=channels,
        has_audio=audio_stream is not None,
    )


def get_duration(path: Path, settings: Settings) -> float:
    return probe_media(path, settings).duration


# --------------------------------------------------------------------------- basic conversion
def to_wav(src: Path, dst: Path, settings: Settings, sample_rate: int = 24000, channels: int = 1) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        ["-i", src, "-vn", "-ac", str(channels), "-ar", str(sample_rate), "-c:a", "pcm_s16le", dst],
        settings,
        "音频格式转换",
    )
    return dst


def apply_atempo_and_volume(
    src: Path,
    dst: Path,
    settings: Settings,
    tempo: float = 1.0,
    volume: float = 1.0,
    sample_rate: int = 24000,
) -> Path:
    tempo = max(0.5, min(2.0, float(tempo)))
    filters: list[str] = []
    if abs(tempo - 1.0) > 1e-6:
        filters.append(f"atempo={tempo:.6f}")
    if abs(volume - 1.0) > 1e-6:
        filters.append(f"volume={max(0.0, volume):.4f}")
    args: list[str | Path] = ["-i", src]
    if filters:
        args += ["-af", ",".join(filters)]
    args += ["-vn", "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", dst]
    _run_ffmpeg(args, settings, "语速/音量调整")
    return dst


def read_wav_pcm16(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise AudioProcessingError("音频位深不受支持", "unsupported_pcm")
        channels = wf.getnchannels()
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate


def write_wav_pcm16(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    data = np.clip(samples, -1.0, 1.0)
    pcm = (data * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


# --------------------------------------------------------------------------- VAD / reference preprocessing
@dataclass
class VadResult:
    sample_rate: int
    frame_seconds: float
    rms_db: np.ndarray
    active: np.ndarray
    speech_ratio: float
    speech_start: float
    speech_end: float
    threshold_db: float


def analyze_voice_activity(wav_path: Path, frame_ms: int = 30) -> VadResult:
    """Energy VAD with hysteresis and blob smoothing, operating on mono PCM16 WAV."""
    samples, rate = read_wav_pcm16(wav_path)
    if samples.size == 0:
        raise AudioProcessingError("参考音频为空", "empty_audio")
    frame_len = max(1, int(rate * frame_ms / 1000))
    n_frames = int(math.ceil(len(samples) / frame_len))
    padded = np.zeros(n_frames * frame_len, dtype=np.float32)
    padded[: len(samples)] = samples
    frames = padded.reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(np.maximum(rms, 1e-7))

    noise_floor = float(np.percentile(rms_db, 10))
    loud = float(np.percentile(rms_db, 95))
    if loud - noise_floor < 12.0:
        # No clear quiet background (e.g. continuous speech without pauses): fall back
        # to an absolute floor instead of rejecting the whole clip as non-speech.
        threshold = max(-55.0, loud - 35.0)
    else:
        threshold = max(noise_floor + 8.0, loud - 35.0, -55.0)
    active = rms_db > threshold

    # Bridge short gaps (< 0.15 s) and drop very short blips (< 0.08 s).
    frame_sec = frame_len / rate
    max_gap = int(round(0.15 / frame_sec))
    gap_count = 0
    for i in range(n_frames):
        if not active[i]:
            gap_count += 1
        else:
            if 0 < gap_count <= max_gap:
                active[i - gap_count : i] = True
            gap_count = 0
    min_blip = max(1, int(round(0.08 / frame_sec)))
    i = 0
    while i < n_frames:
        if active[i]:
            j = i
            while j < n_frames and active[j]:
                j += 1
            if j - i < min_blip:
                active[i:j] = False
            i = j
        else:
            i += 1

    ratio = float(active.mean()) if n_frames else 0.0
    if active.any():
        idx = np.flatnonzero(active)
        start = float(idx[0] * frame_sec)
        end = float(min(len(samples) / rate, (idx[-1] + 1) * frame_sec))
    else:
        start, end = 0.0, 0.0
    return VadResult(
        sample_rate=rate,
        frame_seconds=frame_sec,
        rms_db=rms_db,
        active=active,
        speech_ratio=ratio,
        speech_start=start,
        speech_end=end,
        threshold_db=threshold,
    )


def preprocess_reference_audio(
    src: Path,
    dest: Path,
    settings: Settings,
    work_dir: Path,
) -> dict:
    """Convert to mono, remove long silences, pick the clearest window, normalize loudness.

    Returns metadata: reference_duration, original_active_duration, selected_start,
    selected_end, speech_ratio, cropped, sample_rate.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    raw_wav = work_dir / "reference_raw_16k.wav"
    to_wav(src, raw_wav, settings, sample_rate=settings.reference_sample_rate, channels=1)
    vad = analyze_voice_activity(raw_wav)
    if vad.speech_ratio < 0.08 or vad.speech_end - vad.speech_start < 0.5:
        raise AppError(422, "no_voice_detected", "未检测到清晰人声，请更换为安静环境下录制的人声参考音频")

    samples, rate = read_wav_pcm16(raw_wav)
    pad = 0.06
    start = max(0.0, vad.speech_start - pad)
    end = min(len(samples) / rate, vad.speech_end + pad)
    active_duration = end - start
    if active_duration < 4.0:
        raise AppError(
            422,
            "audio_duration_invalid",
            f"去除静音后有效人声约 {active_duration:.1f} 秒，过短。请上传 5～60 秒、有效人声不少于 4 秒的清晰音频。",
        )

    cropped = False
    selected_start = start
    selected_end = end
    if active_duration > settings.recommended_reference_seconds:
        cropped = True
        window = min(settings.target_reference_seconds, settings.recommended_reference_seconds - 0.5)
        frame_sec = vad.frame_seconds
        n_frames = len(vad.active)
        # Recompute VAD on trimmed region to choose the clearest window.
        s_idx = int(start / frame_sec)
        e_idx = min(n_frames, int(math.ceil(end / frame_sec)))
        a = vad.active[s_idx:e_idx].astype(np.float32)
        energy = np.clip(vad.rms_db[s_idx:e_idx] - vad.threshold_db, -20.0, 30.0)
        score = a * (10.0 + np.maximum(energy, 0.0))
        w_frames = max(1, min(len(score), int(round(window / frame_sec))))
        if len(score) <= w_frames:
            best_s = s_idx
        else:
            csum = np.concatenate([[0.0], np.cumsum(score)])
            window_scores = csum[w_frames:] - csum[:-w_frames]
            # Prefer windows with more active speech on ties.
            active_csum = np.concatenate([[0.0], np.cumsum(a)])
            active_counts = active_csum[w_frames:] - active_csum[:-w_frames]
            best_local = int(np.lexsort((active_counts, window_scores))[-1])
            best_s = s_idx + best_local
        selected_start = max(start, best_s * frame_sec)
        selected_end = min(end, selected_start + window)
        if selected_end - selected_start < window - 1e-6:
            selected_end = min(end, selected_start + window)
            selected_start = max(start, selected_end - window)
    selected_samples = samples[int(selected_start * rate) : int(round(selected_end * rate))]
    selected_wav = work_dir / "reference_selected.wav"
    write_wav_pcm16(selected_wav, selected_samples, rate)

    dest.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        [
            "-i",
            selected_wav,
            "-af",
            f"loudnorm=I=-18:TP=-2:LRA=7,aresample={settings.reference_sample_rate}",
            "-ac",
            "1",
            "-ar",
            str(settings.reference_sample_rate),
            "-c:a",
            "pcm_s16le",
            dest,
        ],
        settings,
        "参考音频响度标准化",
    )
    out_vad = analyze_voice_activity(dest)
    duration = get_duration(dest, settings)
    if duration < 3.0 or out_vad.speech_ratio < 0.05:
        raise AppError(422, "no_voice_detected", "参考音频有效人声不足，请更换更清晰的音频")
    return {
        "reference_duration": round(duration, 3),
        "original_active_duration": round(active_duration, 3),
        "selected_start": round(selected_start, 3),
        "selected_end": round(selected_end, 3),
        "speech_ratio": round(out_vad.speech_ratio, 3),
        "cropped": cropped,
        "sample_rate": settings.reference_sample_rate,
    }


# --------------------------------------------------------------------------- segment fitting
def fit_segment_audio(
    raw_wav: Path,
    out_wav: Path,
    target_duration: float,
    user_speed: float,
    volume: float,
    allow_overrun: bool,
    settings: Settings,
    work_dir: Path | None = None,
) -> dict:
    """Fit raw TTS audio into the target window.

    Rules:
    - user speed is applied first as atempo in [0.75, 1.35];
    - if still too long, speed up further by at most 1.35x;
    - never slow down or time-stretch to fill silence: pad with real silence instead;
    - never truncate speech: if it still does not fit, raise AudioFitError unless
      `allow_overrun` is set and the overrun stays within the documented allowance.
    """
    target = float(target_duration)
    if target <= 0:
        raise AudioFitError("目标时长必须大于 0 秒", {"target_duration": target})
    work = work_dir or out_wav.parent
    work.mkdir(parents=True, exist_ok=True)
    base_wav = work / f"{out_wav.stem}_base.wav"
    fit_wav = work / f"{out_wav.stem}_fit.wav"

    raw_media = probe_media(raw_wav, settings)
    if not raw_media.has_audio or raw_media.duration <= 0:
        raise AudioProcessingError("语音合成输出无效", "invalid_tts_output")
    raw_duration = raw_media.duration

    user_speed = max(settings.speed_min, min(settings.speed_max, float(user_speed or 1.0)))
    volume = max(settings.volume_min, min(settings.volume_max, float(volume or 1.0)))

    # 1) Apply the user's chosen speed and volume.
    apply_atempo_and_volume(
        raw_wav,
        base_wav,
        settings,
        tempo=user_speed,
        volume=volume,
        sample_rate=settings.sample_rate,
    )
    base_duration = get_duration(base_wav, settings)

    # 2) Automatic correction toward the target duration (speed-up only, bounded).
    tolerance = tolerance_for(target)
    overrun_allowance = allowed_overrun_for(target) if allow_overrun else 0.0
    correction_tempo = 1.0
    if base_duration > target + 1e-4:
        needed = base_duration / target
        correction_tempo = min(needed, settings.atempo_max)
        if correction_tempo > 1.0 + 1e-6:
            apply_atempo_and_volume(
                base_wav,
                fit_wav,
                settings,
                tempo=correction_tempo,
                volume=1.0,
                sample_rate=settings.sample_rate,
            )
        else:
            shutil.copyfile(base_wav, fit_wav)
    else:
        shutil.copyfile(base_wav, fit_wav)

    fitted_duration = get_duration(fit_wav, settings)
    overrun = fitted_duration - target
    accepted_overrun = False
    if overrun > tolerance + 1e-6:
        if allow_overrun and overrun <= tolerance + overrun_allowance + 1e-6:
            accepted_overrun = True
        else:
            suggested = round(math.ceil(fitted_duration * 100.0 - 1e-6) / 100.0, 2)
            details = {
                "raw_duration": round(raw_duration, 3),
                "base_duration": round(base_duration, 3),
                "fitted_duration": round(fitted_duration, 3),
                "target_duration": round(target, 3),
                "tolerance": round(tolerance, 3),
                "suggested_min_duration": suggested,
                "user_speed": user_speed,
                "correction_tempo": round(correction_tempo, 3),
                "allow_overrun": allow_overrun,
            }
            extra = ""
            if not allow_overrun and overrun <= tolerance + allowed_overrun_for(target) + 1e-6:
                extra = "如只超出少量，可勾选“接受轻微超时”；"
            raise AudioFitError(
                f"台词过长，无法在不截断语音的前提下压入 {target:.2f} 秒："
                f"当前语速 {user_speed:.2f}× 并自动加速 {correction_tempo:.2f}× 后仍需 "
                f"{fitted_duration:.2f} 秒。请将目标时长延长至至少 {suggested:.2f} 秒，或缩短台词/提高语速。{extra}",
                details,
            )

    padded_seconds = 0.0
    if fitted_duration < target - 1e-4:
        # 3) Pad with silence to the exact target duration. Exact trim only removes
        #    the silence introduced by apad, never any synthesized speech.
        _run_ffmpeg(
            [
                "-i",
                fit_wav,
                "-af",
                f"apad=whole_dur={target:.6f},atrim=0:{target:.6f},asetpts=N/SR/TB",
                "-ac", "1",
                "-ar", str(settings.sample_rate),
                "-c:a", "pcm_s16le",
                out_wav,
            ],
            settings,
            "静音填充",
        )
        padded_seconds = max(0.0, target - fitted_duration)
    else:
        _run_ffmpeg(
            [
                "-i",
                fit_wav,
                "-ac", "1",
                "-ar", str(settings.sample_rate),
                "-c:a", "pcm_s16le",
                out_wav,
            ],
            settings,
            "片段输出",
        )

    actual_duration = get_duration(out_wav, settings)
    # Safety check on the real output file.
    final_overrun = actual_duration - target
    if final_overrun > tolerance + 1e-5 and not (allow_overrun and final_overrun <= tolerance + overrun_allowance + 1e-5):
        raise AudioFitError(
            f"生成结果时长（{actual_duration:.3f}s）与目标时长（{target:.3f}s）误差超出允许范围，请调整时长后重试。",
            {"target_duration": target, "actual_duration": actual_duration, "tolerance": tolerance},
        )
    if actual_duration < target - tolerance - 1e-4:
        raise AudioFitError(
            f"生成结果时长（{actual_duration:.3f}s）明显短于目标时长（{target:.3f}s），请重试。",
            {"target_duration": target, "actual_duration": actual_duration, "tolerance": tolerance},
        )
    return {
        "raw_duration": round(raw_duration, 3),
        "base_duration": round(base_duration, 3),
        "fitted_duration": round(fitted_duration, 3),
        "target_duration": round(target, 3),
        "actual_duration": round(actual_duration, 3),
        "error_seconds": round(actual_duration - target, 3),
        "tolerance": round(tolerance, 3),
        "padded_seconds": round(padded_seconds, 3),
        "overrun": round(max(0.0, actual_duration - target), 3),
        "accepted_overrun": accepted_overrun,
        "user_speed": round(user_speed, 3),
        "correction_tempo": round(correction_tempo, 3),
        "total_tempo": round(user_speed * correction_tempo, 4),
        "volume": round(volume, 3),
    }


# --------------------------------------------------------------------------- loudness / encoding
def _loudnorm_measure(input_wav: Path, settings: Settings) -> dict | None:
    ffmpeg = _require_ffmpeg(settings)
    base_filter = f"loudnorm=I={_TARGET_LUFS}:TP={_TRUE_PEAK}:LRA={_LRA}:print_format=json"
    proc = _run([ffmpeg, "-hide_banner", "-nostdin", "-i", input_wav, "-af", base_filter, "-f", "null", "-"], 120)
    if proc.returncode != 0:
        return None
    text = proc.stderr or ""
    match = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", text)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        for key in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"):
            if key not in data:
                return None
        return data
    except json.JSONDecodeError:
        return None


def _loudnorm_filter(measured: dict | None) -> str:
    if measured:
        return (
            f"loudnorm=I={_TARGET_LUFS}:TP={_TRUE_PEAK}:LRA={_LRA}:"
            f"measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
            f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
            f"offset={measured['target_offset']}:linear=true,aresample={EXPORT_SAMPLE_RATE}"
        )
    return f"loudnorm=I={_TARGET_LUFS}:TP={_TRUE_PEAK}:LRA={_LRA},aresample={EXPORT_SAMPLE_RATE}"


def normalize_and_encode(
    input_wav: Path,
    output_path: Path,
    fmt: str,
    settings: Settings,
    metadata: dict[str, str] | None = None,
    two_pass: bool = True,
) -> Path:
    """Loudness-normalize (-16 LUFS / -1.5 dBTP) and encode to mp3 or wav with AI metadata."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    full_meta: dict[str, str] = {"artist": "AI 声音模仿器", "comment": AI_AUDIO_MARKER}
    if metadata:
        full_meta.update({k: str(v) for k, v in metadata.items() if v is not None})
    # The AI marker is mandatory and cannot be removed by callers.
    comment = full_meta.get("comment", AI_AUDIO_MARKER)
    if AI_AUDIO_MARKER not in comment:
        comment = f"{AI_AUDIO_MARKER} · {comment}"
    full_meta["comment"] = comment

    measured = _loudnorm_measure(input_wav, settings) if two_pass else None
    af = _loudnorm_filter(measured)
    args: list[str | Path] = ["-i", input_wav, "-af", af, "-ac", "1", "-ar", str(EXPORT_SAMPLE_RATE)]
    if fmt == "mp3":
        args += ["-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "3"]
    elif fmt == "wav":
        args += ["-c:a", "pcm_s16le"]
    else:
        raise ValidationAppError("不支持的导出格式", "unsupported_export_format")
    for key, value in full_meta.items():
        args += ["-metadata", f"{key}={value}"]
    args.append(output_path)
    try:
        _run_ffmpeg(args, settings, "响度标准化与编码")
    except AudioProcessingError:
        if measured is None:
            raise
        # Fallback to dynamic one-pass loudnorm if the two-pass measurement is rejected.
        logger.warning("two-pass loudnorm failed, falling back to single-pass")
        args_fallback: list[str | Path] = [
            "-i", input_wav, "-af", _loudnorm_filter(None), "-ac", "1", "-ar", str(EXPORT_SAMPLE_RATE)
        ]
        if fmt == "mp3":
            args_fallback += ["-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "3"]
        else:
            args_fallback += ["-c:a", "pcm_s16le"]
        for key, value in full_meta.items():
            args_fallback += ["-metadata", f"{key}={value}"]
        args_fallback.append(output_path)
        _run_ffmpeg(args_fallback, settings, "响度标准化与编码")
    return output_path


# --------------------------------------------------------------------------- timeline mixing
def mix_timeline(
    clips: Sequence[tuple[Path, float, float, str]],
    total_duration: float,
    out_wav: Path,
    settings: Settings,
    loudnorm: bool = True,
) -> Path:
    """Place fitted clips at absolute times; preserve gaps; optionally normalize loudness.

    clips: (wav_path, start_seconds, duration_seconds, segment_id)
    """
    if not clips:
        raise AudioProcessingError("没有可混音的音频片段", "no_audio_clips")
    total = float(total_duration)
    if total <= 0:
        raise AudioProcessingError("项目总时长必须大于 0", "invalid_total_duration")
    ordered = sorted(clips, key=lambda c: c[1])
    prev_end = 0.0
    prev_id = None
    for path, start, dur, seg_id in ordered:
        if start < -1e-6:
            raise AudioProcessingError("片段开始时间不能为负数", "invalid_timeline")
        if start < prev_end - 0.004:
            raise AppError(
                422,
                "actual_timeline_overlap",
                "片段实际生成时长超出了下一段的开始时间，请延长下一段开始时间或缩短前一段。",
                {"previous_segment_id": prev_id, "segment_id": seg_id, "previous_end": round(prev_end, 3), "next_start": round(start, 3)},
            )
        prev_end = max(prev_end, start + dur)
        prev_id = seg_id

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    args: list[str | Path] = []
    filter_parts: list[str] = []
    labels: list[str] = []
    input_index = 0
    for path, start, _dur, _seg_id in ordered:
        if not path.is_file():
            raise AudioProcessingError("片段音频文件缺失，请重新生成对应片段", "segment_audio_missing")
        args += ["-i", path]
        delay_ms = max(0, int(round(start * 1000)))
        label = f"d{input_index}"
        filter_parts.append(f"[{input_index}:a]aresample={settings.sample_rate},adelay={delay_ms}:all=1[{label}]")
        labels.append(f"[{label}]")
        input_index += 1
    if input_index == 1:
        filter_parts.append(f"{labels[0]}anull[mixed]")
    else:
        filter_parts.append(
            "".join(labels) + f"amix=inputs={input_index}:duration=longest:dropout_transition=0:normalize=0[mixed]"
        )
    tail = f"[mixed]apad=whole_dur={total:.6f},atrim=0:{total:.6f},asetpts=N/SR/TB"
    if loudnorm:
        tail += f",loudnorm=I={_TARGET_LUFS}:TP={_TRUE_PEAK}:LRA={_LRA},aresample={settings.sample_rate}"
    tail += "[out]"
    filter_parts.append(tail)
    args += [
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[out]",
        "-ac", "1",
        "-ar", str(settings.sample_rate),
        "-c:a", "pcm_s16le",
        out_wav,
    ]
    _run_ffmpeg(args, settings, "时间轴混音")
    return out_wav


# --------------------------------------------------------------------------- subtitles
def build_srt(segments: Iterable) -> str:
    lines: list[str] = []
    index = 1
    for seg in sorted(segments, key=lambda s: (s.start_time, s.sort_order)):
        speaker = (getattr(seg, "speaker_name", "") or "").strip()
        text = (getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        start = max(0.0, float(seg.start_time))
        end = max(start + 0.05, float(seg.end_time))
        content = f"{speaker}：{text}" if speaker else text
        # Multi-line dialogue is kept readable in SRT.
        content = "\n".join(line.strip() for line in content.splitlines() if line.strip())
        lines.append(f"{index}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{content}\n")
        index += 1
    return "\n".join(lines)
