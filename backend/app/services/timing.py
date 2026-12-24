"""Timing utilities: duration estimation, auto layout, overlap validation, fit advisory."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from ..errors import ValidationAppError

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
SOFT_PUNCT_RE = re.compile(r"[,，、;；:：]")
HARD_PUNCT_RE = re.compile(r"[.。!！?？]")
ELLIPSIS_RE = re.compile(r"(?:…|\.{3,}|—{2,}|-{2,})")

DEFAULT_SPEECH_RATE = 4.2  # Chinese characters per second, neutral narration
DEFAULT_MIN_DURATION = 0.8
DEFAULT_IMPORT_GAP = 0.15
IMPORT_TAIL_PADDING = 0.35


def estimate_speech_duration(text: str) -> float:
    """Estimate neutral speaking time (seconds) for mixed Chinese/Latin text."""
    content = (text or "").strip()
    if not content:
        return 0.0
    cjk = len(CJK_RE.findall(content))
    words = len(LATIN_WORD_RE.findall(content))
    numbers = len(NUMBER_RE.findall(content))
    # Punctuation inside numbers (decimal points) must not be counted as pauses.
    punctuation_text = NUMBER_RE.sub(" ", content)
    soft = len(SOFT_PUNCT_RE.findall(punctuation_text))
    hard = len(HARD_PUNCT_RE.findall(punctuation_text))
    ellipsis = len(ELLIPSIS_RE.findall(punctuation_text))
    duration = (
        cjk / DEFAULT_SPEECH_RATE
        + words * 0.36
        + numbers * 0.16
        + soft * 0.16
        + hard * 0.24
        + ellipsis * 0.18
    )
    # Any non-empty utterance costs at least a short breath.
    return round(max(duration, 0.55), 3)


def tolerance_for(target: float) -> float:
    """Allowed absolute deviation: max(0.2s, 2% of target)."""
    return max(0.2, target * 0.02)


def allowed_overrun_for(target: float) -> float:
    """Extra overrun accepted only when the user explicitly opts in."""
    return max(0.5, target * 0.10)


def parse_time_text(value: str | float | int) -> float:
    """Parse seconds or `mm:ss.SSS` / `hh:mm:ss.SSS` into seconds."""
    if isinstance(value, (int, float)):
        result = float(value)
        if not math.isfinite(result) or result < 0:
            raise ValueError("时间必须是非负数字")
        return result
    text = str(value).strip()
    if not text:
        raise ValueError("时间不能为空")
    text = text.replace("：", ":")
    if ":" not in text:
        result = float(text)
        if not math.isfinite(result) or result < 0:
            raise ValueError("时间必须是非负数字")
        return result
    parts = text.split(":")
    if len(parts) not in (2, 3):
        raise ValueError("时间格式应为 mm:ss.SSS")
    try:
        nums = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError("时间格式应为 mm:ss.SSS") from exc
    if any(n < 0 for n in nums) or any(math.isnan(n) for n in nums):
        raise ValueError("时间不能为负数")
    if len(parts) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise ValueError("秒数应小于 60")
        return minutes * 60 + seconds
    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise ValueError("分钟和秒数应小于 60")
    return hours * 3600 + minutes * 60 + seconds


def format_mmss(seconds: float) -> str:
    millis = max(0, int(round(seconds * 1000)))
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{minutes:02d}:{secs:02d}.{millis:03d}"


def format_srt_time(seconds: float) -> str:
    millis = max(0, int(round(seconds * 1000)))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def round3(value: float) -> float:
    return round(value + 1e-9, 3)


def compute_auto_layout(
    texts: Sequence[str],
    total_duration: float,
    gap: float = 0.0,
    min_duration: float = DEFAULT_MIN_DURATION,
    weights: Sequence[float] | None = None,
) -> list[tuple[float, float]]:
    """Distribute `total_duration` across segments proportional to text length.

    Durations never fall below `min_duration`. Gaps consume time between segments
    (not after the last). Raises ValidationAppError when the budget is impossible.
    """
    n = len(texts)
    if n == 0:
        return []
    if not math.isfinite(total_duration) or total_duration <= 0:
        raise ValidationAppError("总时长必须大于 0 秒", "invalid_total_duration")
    if total_duration > 7200:
        raise ValidationAppError("总时长不能超过 7200 秒", "invalid_total_duration")
    gap = max(0.0, gap)
    available = total_duration - gap * (n - 1)
    if available < min_duration * n - 1e-9:
        minimum_total = gap * (n - 1) + min_duration * n
        raise ValidationAppError(
            f"总时长不足以容纳 {n} 个片段（每段至少 {min_duration:.1f} 秒，间隔 {gap:.2f} 秒），"
            f"至少需要 {minimum_total:.2f} 秒",
            "duration_too_short",
            {"minimum_total": round3(minimum_total), "gap": gap, "min_duration": min_duration},
        )

    raw_weights = list(weights) if weights is not None else [max(estimate_speech_duration(t), 0.3) for t in texts]
    raw_weights = [max(float(w), 0.05) for w in raw_weights]

    # Water-filling: fix segments that would fall below min_duration, redistribute the rest.
    alloc = [0.0] * n
    free = list(range(n))
    remaining = available
    while free:
        weight_sum = sum(raw_weights[i] for i in free)
        proposals = {i: remaining * raw_weights[i] / weight_sum for i in free}
        below = [i for i in free if proposals[i] < min_duration - 1e-9]
        if not below:
            for i in free:
                alloc[i] = proposals[i]
            break
        for i in below:
            alloc[i] = min_duration
            remaining -= min_duration
            free.remove(i)
        if remaining < min_duration * len(free) - 1e-9 and free:
            # Should not happen because of the budget check, kept as a safety net.
            raise ValidationAppError("总时长不足以完成自动排布", "duration_too_short")

    # Millisecond rounding while preserving the exact total.
    total_ms = int(round(available * 1000))
    min_ms = int(round(min_duration * 1000))
    ms = [max(min_ms, int(round(a * 1000))) for a in alloc]
    diff = total_ms - sum(ms)
    idx = n - 1
    ms[idx] += diff
    # If rounding the last segment broke its minimum, take/give milliseconds from larger ones.
    if ms[idx] < min_ms:
        need = min_ms - ms[idx]
        ms[idx] = min_ms
        for j in sorted(range(n - 1), key=lambda k: ms[k], reverse=True):
            if need <= 0:
                break
            take = min(need, ms[j] - min_ms)
            ms[j] -= take
            need -= take
    elif diff > 0 and idx >= 0:
        pass

    schedule: list[tuple[float, float]] = []
    cursor = 0.0
    for i, duration_ms in enumerate(ms):
        start = round3(cursor)
        end = round3(cursor + duration_ms / 1000.0)
        schedule.append((start, end))
        cursor = end + gap
    return schedule


def natural_layout(texts: Sequence[str], gap: float = DEFAULT_IMPORT_GAP) -> list[tuple[float, float]]:
    """Comfortable default schedule: estimated speech + tail padding + gap."""
    schedule: list[tuple[float, float]] = []
    cursor = 0.0
    for text in texts:
        duration = max(1.0, round(estimate_speech_duration(text) + IMPORT_TAIL_PADDING, 2))
        start = round3(cursor)
        end = round3(cursor + duration)
        schedule.append((start, end))
        cursor = end + max(0.0, gap)
    return schedule


@dataclass
class TimelineLike:
    id: str | None
    speaker_name: str
    text: str
    voice_id: str | None
    start_time: float
    end_time: float
    sort_order: int


def check_timeline(segments: Iterable) -> list[dict]:
    """Return validation issues (empty times, bad ranges, overlaps, missing voices/text)."""
    issues: list[dict] = []
    ordered = sorted(segments, key=lambda s: s.sort_order)
    prev = None
    for seg in ordered:
        seg_id = getattr(seg, "id", None)
        text = (getattr(seg, "text", None) or "").strip()
        if not text:
            issues.append({"segment_id": seg_id, "code": "text_empty", "message": "台词内容不能为空"})
        if not getattr(seg, "voice_id", None):
            issues.append({"segment_id": seg_id, "code": "voice_missing", "message": "尚未为该片段选择音色"})
        start = float(getattr(seg, "start_time", 0.0))
        end = float(getattr(seg, "end_time", 0.0))
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0:
            issues.append({"segment_id": seg_id, "code": "time_invalid", "message": "开始时间必须是非负数字"})
        elif end <= start + 1e-6:
            issues.append(
                {
                    "segment_id": seg_id,
                    "code": "time_range_invalid",
                    "message": f"结束时间（{end:.3f}s）必须晚于开始时间（{start:.3f}s）",
                }
            )
        if prev is not None:
            prev_end = float(getattr(prev, "end_time", 0.0))
            if start < prev_end - 1e-3:
                overlap = round3(prev_end - start)
                issues.append(
                    {
                        "segment_id": seg_id,
                        "code": "timeline_overlap",
                        "message": (
                            f"与上一片段（{getattr(prev, 'speaker_name', '')}）时间重叠 {overlap:.3f} 秒："
                            f"当前开始 {start:.3f}s，上一段结束 {prev_end:.3f}s"
                        ),
                        "previous_segment_id": getattr(prev, "id", None),
                    }
                )
        prev = seg
    return issues


def fit_advisory(
    segment_id: str,
    text: str,
    start_time: float,
    end_time: float,
    speed: float,
    allow_overrun: bool = False,
    atempo_max: float = 1.35,
) -> dict:
    """Estimate whether the line fits into its target window at the allowed tempo."""
    natural = estimate_speech_duration(text)
    target = max(0.0, end_time - start_time)
    user_speed = max(0.75, min(1.35, float(speed or 1.0)))
    base = natural / user_speed
    needed_correction = base / target if target > 1e-6 else float("inf")
    min_target = base / atempo_max
    tol = tolerance_for(target)
    overrun_allowance = allowed_overrun_for(target) if allow_overrun else 0.0
    # What the pipeline would do: speed up at most 1.35x; never slow down to fill.
    if needed_correction <= atempo_max + 1e-9:
        feasible = True
    else:
        fitted = base / atempo_max
        feasible = allow_overrun and fitted <= target + tol + overrun_allowance
    expected_rate = needed_correction
    suggested = round3(min_target) if not feasible or needed_correction <= atempo_max else None
    if target <= 0:
        message = "目标时长必须大于 0 秒"
        feasible = False
    elif not feasible:
        base_target = base / atempo_max
        message = (
            f"目标时长不足：台词按当前语速约需 {base:.2f} 秒，即使加速到 {atempo_max:.2f}× 仍需 "
            f"{base_target:.2f} 秒。建议将时长延长至至少 {max(base_target, 0.1):.2f} 秒，或缩短台词/提高语速。"
        )
        suggested = round3(max(base_target, 0.1))
    elif needed_correction > 1.0 + 1e-9:
        message = f"生成时将自动加速约 {needed_correction:.2f}×（上限 {atempo_max:.2f}×）以贴合目标时长。"
    else:
        message = "生成后若短于目标时长，将以自然停顿/静音补齐，不拉伸语音。"
    return {
        "segment_id": segment_id,
        "natural_duration": round3(natural),
        "target_duration": round3(target),
        "expected_rate": round(expected_rate, 3) if math.isfinite(expected_rate) else 99.0,
        "feasible": feasible,
        "suggested_min_duration": suggested if (not feasible or (needed_correction > atempo_max)) else None,
        "message": message,
    }
