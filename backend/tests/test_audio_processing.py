"""Audio pipeline tests: reference preprocessing, segment fitting, mixing, loudness, SRT."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.errors import AppError  # noqa: E402
from app.services import audio_processing as ap  # noqa: E402
from app.services.audio_processing import (  # noqa: E402
    AudioFitError,
    analyze_voice_activity,
    build_srt,
    fit_segment_audio,
    get_duration,
    mix_timeline,
    normalize_and_encode,
    preprocess_reference_audio,
    probe_media,
    read_wav_pcm16,
)
from utils import make_media, write_tone_wav  # noqa: E402

pytestmark = pytest.mark.skipif(
    ap.resolve_ffmpeg(ap.Settings(_env_file=None)) is None,
    reason="FFmpeg is not available in this environment",
)


@pytest.fixture(scope="module")
def base_settings():
    settings = ap.Settings(_env_file=None)
    return settings


@pytest.fixture()
def settings(tmp_path, base_settings):
    return base_settings.model_copy(update={"data_dir": tmp_path / "data"})


# --------------------------------------------------------------------------- VAD / preprocessing
def test_vad_separates_tone_from_silence(tmp_path):
    wav = write_tone_wav(tmp_path / "tone.wav", 2.0, lead_silence=1.0, tail_silence=1.0)
    vad = analyze_voice_activity(wav)
    assert vad.speech_ratio == pytest.approx(2.0 / 4.0, abs=0.08)
    assert 0.85 <= vad.speech_start <= 1.1
    assert 2.9 <= vad.speech_end <= 3.15
    silent = write_tone_wav(tmp_path / "silence.wav", 3.0, amplitude=0.0)
    result = analyze_voice_activity(silent)
    assert result.speech_ratio == 0.0
    assert result.speech_start == 0.0 and result.speech_end == 0.0


def test_vad_accepts_continuous_speech_without_pauses(tmp_path):
    # Clean speech with no silence at either edge must still be treated as voice.
    wav = write_tone_wav(tmp_path / "continuous.wav", 3.0)
    vad = analyze_voice_activity(wav)
    assert vad.speech_ratio > 0.9
    assert vad.speech_start == 0.0
    assert vad.speech_end == pytest.approx(3.0, abs=0.1)


def test_preprocess_reference_audio(tmp_path, settings):
    src = make_media(tmp_path / "ref.wav", seconds=12.0, fmt="wav")
    dest = tmp_path / "out" / "reference.wav"
    work = tmp_path / "work"
    meta = preprocess_reference_audio(src, dest, settings, work)
    assert dest.is_file()
    media = probe_media(dest, settings)
    assert media.channels == 1
    assert media.sample_rate == settings.reference_sample_rate == 16000
    assert media.has_audio
    assert meta["cropped"] is False
    assert meta["sample_rate"] == 16000
    assert 10.0 <= meta["reference_duration"] <= 11.5  # 12s minus both edge silences
    assert 0.0 <= meta["selected_start"] <= 1.2
    assert meta["speech_ratio"] > 0.8


def test_preprocess_long_reference_selects_clearest_window(tmp_path, settings):
    # 22 seconds total -> active speech ~20s > recommended 15s -> auto crop to ~10s.
    src = make_media(tmp_path / "long.wav", seconds=22.0, fmt="wav")
    dest = tmp_path / "long_ref.wav"
    meta = preprocess_reference_audio(src, dest, settings, tmp_path / "work")
    assert meta["cropped"] is True
    assert 9.0 <= meta["reference_duration"] <= 11.5
    assert meta["original_active_duration"] > 18.0
    assert dest.is_file()


def test_preprocess_rejects_silence(tmp_path, settings):
    src = write_tone_wav(tmp_path / "silence.wav", 8.0, amplitude=0.0)
    with pytest.raises(AppError) as exc:
        preprocess_reference_audio(src, tmp_path / "out.wav", settings, tmp_path / "work")
    assert exc.value.status_code == 422
    assert exc.value.code == "no_voice_detected"


def test_preprocess_rejects_too_short_active_speech(tmp_path, settings):
    # 6.5s total with 2.9s silence on each side leaves only 0.7s of speech.
    src = make_media(tmp_path / "tiny.wav", seconds=6.5, fmt="wav", edge_silence=2.9)
    with pytest.raises(AppError) as exc:
        preprocess_reference_audio(src, tmp_path / "out.wav", settings, tmp_path / "work")
    assert exc.value.code in {"audio_duration_invalid", "no_voice_detected"}
    assert exc.value.status_code == 422


# --------------------------------------------------------------------------- segment fitting
def test_fit_segment_pads_silence_to_exact_target(tmp_path, settings):
    raw = write_tone_wav(tmp_path / "raw.wav", 1.2)
    out = tmp_path / "fit.wav"
    meta = fit_segment_audio(raw, out, target_duration=3.0, user_speed=1.0, volume=1.0, allow_overrun=False, settings=settings)
    actual = get_duration(out, settings)
    assert abs(actual - 3.0) <= 0.02
    assert abs(meta["actual_duration"] - actual) <= 0.01
    assert meta["padded_seconds"] == pytest.approx(1.8, abs=0.05)
    assert meta["correction_tempo"] == pytest.approx(1.0, abs=0.01)
    assert meta["accepted_overrun"] is False
    # The padded tail must be true silence, and the original speech must not be stretched.
    samples, rate = read_wav_pcm16(out)
    assert len(samples) / rate == pytest.approx(3.0, abs=0.02)
    tail = samples[int(2.2 * rate) : int(2.9 * rate)]
    assert float(np.max(np.abs(tail))) < 1e-3
    head = samples[int(0.1 * rate) : int(1.0 * rate)]
    assert float(np.sqrt(np.mean(head * head))) > 0.05


def test_fit_segment_speeds_up_long_audio_within_tolerance(tmp_path, settings):
    # 4.0s raw speech into 3.2s target needs 1.25x automatic correction (< 1.35 limit).
    raw = write_tone_wav(tmp_path / "raw.wav", 4.0)
    out = tmp_path / "fit.wav"
    meta = fit_segment_audio(raw, out, target_duration=3.2, user_speed=1.0, volume=1.0, allow_overrun=False, settings=settings)
    actual = get_duration(out, settings)
    assert meta["correction_tempo"] == pytest.approx(1.25, abs=0.02)
    assert meta["accepted_overrun"] is False
    assert abs(actual - 3.2) <= max(0.2, 3.2 * 0.02) + 0.01
    assert meta["padded_seconds"] == 0.0
    assert actual <= 3.2 + 0.21


def test_fit_segment_applies_user_speed_and_volume(tmp_path, settings):
    raw = write_tone_wav(tmp_path / "raw.wav", 2.0)
    fast = tmp_path / "fast.wav"
    slow = tmp_path / "slow.wav"
    meta_fast = fit_segment_audio(raw, fast, 3.0, user_speed=1.35, volume=0.5, allow_overrun=False, settings=settings)
    # 2.0 / 1.35 = 1.481s speech, padded to 3.0
    assert meta_fast["base_duration"] == pytest.approx(2.0 / 1.35, abs=0.05)
    assert meta_fast["user_speed"] == 1.35
    assert meta_fast["volume"] == 0.5
    assert meta_fast["padded_seconds"] == pytest.approx(3.0 - 2.0 / 1.35, abs=0.07)
    meta_slow = fit_segment_audio(raw, slow, 3.5, user_speed=0.75, volume=1.0, allow_overrun=False, settings=settings)
    # 2.0 / 0.75 = 2.667s <= 3.5 -> padded, never stretched beyond the 0.75x atempo.
    assert meta_slow["base_duration"] == pytest.approx(2.0 / 0.75, abs=0.06)
    assert meta_slow["correction_tempo"] == pytest.approx(1.0, abs=1e-6)
    assert meta_slow["padded_seconds"] == pytest.approx(3.5 - 2.0 / 0.75, abs=0.08)


def test_fit_segment_rejects_overlong_speech_without_truncation(tmp_path, settings):
    raw = write_tone_wav(tmp_path / "raw.wav", 4.0)
    out = tmp_path / "fit.wav"
    with pytest.raises(AudioFitError) as exc:
        fit_segment_audio(raw, out, target_duration=2.0, user_speed=1.0, volume=1.0, allow_overrun=False, settings=settings)
    err = exc.value
    assert err.status_code == 422
    assert err.code == "audio_fit_failed"
    details = err.details
    assert details["suggested_min_duration"] == pytest.approx(4.0 / 1.35, abs=0.2)
    assert "台词过长" in err.message
    assert "延长至至少" in err.message
    # No output should be left behind to masquerade as a truncated success.
    assert not out.exists()


def test_fit_segment_allow_overrun_accepts_small_excess_only(tmp_path, settings):
    raw = write_tone_wav(tmp_path / "raw.wav", 3.0)
    # base 3.0 -> capped at 1.35x = 2.222s. Target 2.0, tolerance 0.2 -> 0.222 over.
    strict_out = tmp_path / "strict.wav"
    with pytest.raises(AudioFitError):
        fit_segment_audio(raw, strict_out, 2.0, 1.0, 1.0, False, settings)

    lenient_out = tmp_path / "lenient.wav"
    meta = fit_segment_audio(raw, lenient_out, 2.0, 1.0, 1.0, True, settings)
    actual = get_duration(lenient_out, settings)
    assert meta["accepted_overrun"] is True
    assert meta["correction_tempo"] == pytest.approx(1.35, abs=0.01)
    assert 2.2 <= actual <= 2.75
    # Overrun beyond tolerance + allowance (0.2 + 0.5) is still rejected.
    far_out = tmp_path / "far.wav"
    with pytest.raises(AudioFitError):
        fit_segment_audio(write_tone_wav(tmp_path / "raw2.wav", 4.5), far_out, 2.0, 1.0, 1.0, True, settings)


# --------------------------------------------------------------------------- loudness / encode
def _ffprobe_tags(path: Path) -> dict[str, str]:
    ffprobe = ap.resolve_ffprobe(ap.Settings(_env_file=None))
    assert ffprobe is not None
    proc = subprocess.run(
        [str(ffprobe), "-v", "error", "-print_format", "json", "-show_format", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    data = json.loads(proc.stdout.decode("utf-8", "replace"))
    return {str(k).lower(): str(v) for k, v in (data.get("format", {}).get("tags") or {}).items()}


@pytest.mark.parametrize("fmt", ["mp3", "wav"])
def test_normalize_and_encode_writes_ai_metadata(tmp_path, settings, fmt):
    src = write_tone_wav(tmp_path / "mix.wav", 2.0)
    out = tmp_path / f"export.{fmt}"
    normalize_and_encode(src, out, fmt, settings, metadata={"title": "测试项目"})
    media = probe_media(out, settings)
    assert media.has_audio
    assert 1.9 <= media.duration <= 2.2
    assert media.channels == 1
    assert media.sample_rate == 24000
    tags = _ffprobe_tags(out)
    joined = " | ".join(tags.values())
    assert "AI 生成语音" in joined, tags
    assert "测试项目" in joined, tags
    assert "AI 声音模仿器" in joined, tags
    if fmt == "mp3":
        assert tags.get("comment", "").startswith("AI 生成语音")
        assert "测试项目" in tags.get("title", "")


# --------------------------------------------------------------------------- mixing
def test_mix_timeline_preserves_gaps_and_total_duration(tmp_path, settings):
    clip_a = write_tone_wav(tmp_path / "a.wav", 1.0)
    clip_b = write_tone_wav(tmp_path / "b.wav", 1.0, freq=330.0)
    out = tmp_path / "mix.wav"
    mix_timeline([(clip_a, 0.0, 1.0, "a"), (clip_b, 2.0, 1.0, "b")], total_duration=3.5, out_wav=out, settings=settings, loudnorm=False)
    media = probe_media(out, settings)
    assert media.duration == pytest.approx(3.5, abs=0.05)
    samples, rate = read_wav_pcm16(out)
    # Gap between 1.05s and 1.95s must remain silent (no stretching / filling).
    gap = samples[int(1.08 * rate) : int(1.92 * rate)]
    assert float(np.max(np.abs(gap))) < 2e-3
    # And both clips must actually be audible.
    assert float(np.sqrt(np.mean(samples[int(0.1 * rate) : int(0.9 * rate)] ** 2))) > 0.03
    assert float(np.sqrt(np.mean(samples[int(2.1 * rate) : int(2.9 * rate)] ** 2))) > 0.03


def test_mix_timeline_rejects_real_overlap(tmp_path, settings):
    clip_a = write_tone_wav(tmp_path / "a.wav", 1.2)
    clip_b = write_tone_wav(tmp_path / "b.wav", 0.5, freq=330.0)
    with pytest.raises(AppError) as exc:
        mix_timeline([(clip_a, 0.0, 1.2, "a"), (clip_b, 1.0, 0.5, "b")], total_duration=2.0, out_wav=tmp_path / "m.wav", settings=settings)
    assert exc.value.code == "actual_timeline_overlap"
    assert exc.value.status_code == 422


# --------------------------------------------------------------------------- subtitles
def test_build_srt_ordering_and_timestamps():
    class Seg:
        def __init__(self, speaker, text, start, end, order):
            self.speaker_name = speaker
            self.text = text
            self.start_time = start
            self.end_time = end
            self.sort_order = order

    segs = [
        Seg("小红", "第二句", 2.0, 4.25, 1),
        Seg("小明", "第一句", 0.0, 2.0, 0),
        Seg("旁白", "", 5.0, 6.0, 2),
        Seg("旁白", "最后一句", 6.0, 8.5, 3),
    ]
    srt = build_srt(segs)
    blocks = [b for b in srt.strip().split("\n\n") if b.strip()]
    assert len(blocks) == 3
    first = blocks[0].splitlines()
    assert first[0] == "1"
    assert first[1] == "00:00:00,000 --> 00:00:02,000"
    assert first[2] == "小明：第一句"
    second = blocks[1].splitlines()
    assert second[0] == "2"
    assert second[1] == "00:00:02,000 --> 00:00:04,250"
    assert second[2] == "小红：第二句"
    third = blocks[2].splitlines()
    assert third[0] == "3"
    assert third[1] == "00:00:06,000 --> 00:00:08,500"
    assert third[2] == "旁白：最后一句"
