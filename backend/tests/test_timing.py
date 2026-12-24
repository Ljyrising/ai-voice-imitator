"""Timing tests: estimation, tolerance, auto layout, timeline checks, fit advisory."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.errors import ValidationAppError  # noqa: E402
from app.services import timing  # noqa: E402


# --------------------------------------------------------------------------- estimation
def test_estimate_speech_duration_mixed_text():
    assert timing.estimate_speech_duration("") == 0.0
    assert timing.estimate_speech_duration("   ") == 0.0
    # Very short text still reserves a minimal breath.
    assert timing.estimate_speech_duration("嗯") == 0.55
    # 6 CJK chars / 4.2
    assert timing.estimate_speech_duration("今天天气不错") == pytest.approx(6 / 4.2, abs=0.001)
    # Latin words: 0.36s each
    assert timing.estimate_speech_duration("hello wonderful world") == pytest.approx(1.08, abs=0.001)
    # A decimal number must not be counted as sentence punctuation.
    expected = 5 / 4.2 + 1 * 0.16
    assert timing.estimate_speech_duration("数字 2.5 的意义") == pytest.approx(expected, abs=0.001)
    # Punctuation adds pauses.
    with_punct = timing.estimate_speech_duration("你好，世界。")
    without = timing.estimate_speech_duration("你好世界")
    assert with_punct == pytest.approx(without + 0.16 + 0.24, abs=0.002)


def test_estimate_is_monotonic_and_deterministic():
    short = timing.estimate_speech_duration("你好")
    long = timing.estimate_speech_duration("你好，今天天气真不错，我们一起去公园散步吧。")
    assert long > short
    assert timing.estimate_speech_duration("重复文本") == timing.estimate_speech_duration("重复文本")


# --------------------------------------------------------------------------- tolerance
def test_tolerance_and_overrun_rules():
    # max(0.2s, 2% of target)
    assert timing.tolerance_for(2.0) == pytest.approx(0.2)
    assert timing.tolerance_for(9.0) == pytest.approx(0.2)
    assert timing.tolerance_for(30.0) == pytest.approx(0.6)
    # opt-in overrun allowance: max(0.5s, 10%)
    assert timing.allowed_overrun_for(2.0) == pytest.approx(0.5)
    assert timing.allowed_overrun_for(12.0) == pytest.approx(1.2)


# --------------------------------------------------------------------------- parsing time text
def test_parse_time_text_formats():
    assert timing.parse_time_text("00:02.000") == 2.0
    assert timing.parse_time_text("01:02.500") == 62.5
    assert timing.parse_time_text("01：02.500") == 62.5
    assert timing.parse_time_text("01:02:03.250") == 3723.25
    assert timing.parse_time_text("3.5") == 3.5
    assert timing.parse_time_text(4) == 4.0


@pytest.mark.parametrize("bad", ["", "abc", "00:61.000", "-1", "1:2:3:4", "12:99"])
def test_parse_time_text_rejects_invalid(bad):
    with pytest.raises(ValueError):
        timing.parse_time_text(bad)


def test_format_helpers():
    assert timing.format_mmss(62.3456) == "01:02.346"
    assert timing.format_mmss(0) == "00:00.000"
    assert timing.format_srt_time(3723.5) == "01:02:03,500"
    assert timing.format_srt_time(0.05) == "00:00:00,050"


# --------------------------------------------------------------------------- auto layout
def test_auto_layout_distributes_total_by_text_length():
    texts = ["短句", "这是一段明显更长的台词内容，用来检查自动排布是否按文字长度分配时间。"]
    schedule = timing.compute_auto_layout(texts, total_duration=10.0, gap=0.0)
    assert len(schedule) == 2
    (s0, e0), (s1, e1) = schedule
    assert s0 == 0.0
    assert e0 == pytest.approx(s1, abs=0.002)
    assert e1 == pytest.approx(10.0, abs=0.002)
    assert (e1 - s1) > (e0 - s0) * 3


def test_auto_layout_respects_gaps_and_exact_total():
    texts = ["第一句台词", "第二句稍微长一点的台词", "第三句", "第四句台词更长一些"]
    schedule = timing.compute_auto_layout(texts, total_duration=20.0, gap=0.25, min_duration=0.8)
    assert schedule[0][0] == 0.0
    for i in range(1, len(schedule)):
        assert schedule[i][0] == pytest.approx(schedule[i - 1][1] + 0.25, abs=0.002)
    durations = [e - s for s, e in schedule]
    assert sum(durations) + 0.25 * (len(texts) - 1) == pytest.approx(20.0, abs=0.003)
    assert all(d >= 0.8 - 1e-6 for d in durations)


def test_auto_layout_enforces_minimum_duration():
    # One very long line tries to starve the others, but each keeps >= min_duration.
    texts = ["短", "短", "这是一段非常非常非常非常非常长而且需要占用大量时间的台词内容"]
    schedule = timing.compute_auto_layout(texts, total_duration=6.0, gap=0.0, min_duration=0.8)
    durations = [e - s for s, e in schedule]
    assert durations[0] >= 0.8 - 1e-6
    assert durations[1] >= 0.8 - 1e-6
    assert durations[2] >= durations[0]
    assert sum(durations) == pytest.approx(6.0, abs=0.003)


def test_auto_layout_rounding_preserves_total_milliseconds():
    texts = [f"第{i}段台词内容" for i in range(7)]
    schedule = timing.compute_auto_layout(texts, total_duration=9.123, gap=0.1)
    durations = [e - s for s, e in schedule]
    assert sum(durations) == pytest.approx(9.123 - 0.1 * 6, abs=0.002)
    assert schedule[-1][1] == pytest.approx(9.123, abs=0.002)


def test_auto_layout_rejects_impossible_budget():
    with pytest.raises(ValidationAppError) as exc:
        timing.compute_auto_layout(["a", "b", "c", "d"], total_duration=2.0, gap=0.2, min_duration=0.8)
    assert exc.value.code == "duration_too_short"
    assert exc.value.status_code == 422
    with pytest.raises(ValidationAppError) as exc2:
        timing.compute_auto_layout(["a"], total_duration=0)
    assert exc2.value.code == "invalid_total_duration"


def test_natural_layout_is_ordered_and_non_overlapping():
    texts = ["你好", "今天天气真不错，我们出去走走吧。", "再见"]
    schedule = timing.natural_layout(texts, gap=0.15)
    assert schedule[0][0] == 0.0
    for i, (start, end) in enumerate(schedule):
        assert end - start >= 1.0
        if i:
            assert start == pytest.approx(schedule[i - 1][1] + 0.15, abs=0.002)


# --------------------------------------------------------------------------- timeline checks
def _seg(seg_id, speaker="小明", text="你好", voice_id="v1", start=0.0, end=1.0, order=0):
    return timing.TimelineLike(
        id=seg_id,
        speaker_name=speaker,
        text=text,
        voice_id=voice_id,
        start_time=start,
        end_time=end,
        sort_order=order,
    )


def test_check_timeline_clean():
    segs = [_seg("a", start=0.0, end=1.0, order=0), _seg("b", start=1.0, end=2.5, order=1)]
    assert timing.check_timeline(segs) == []


def test_check_timeline_detects_overlap_and_range_errors():
    segs = [
        _seg("a", speaker="甲", start=0.0, end=2.0, order=0),
        _seg("b", speaker="乙", start=1.5, end=3.0, order=1),
        _seg("c", speaker="丙", start=3.5, end=3.0, order=2),
    ]
    issues = timing.check_timeline(segs)
    codes = [i["code"] for i in issues]
    assert "timeline_overlap" in codes
    overlap = next(i for i in issues if i["code"] == "timeline_overlap")
    assert overlap["segment_id"] == "b"
    assert overlap["previous_segment_id"] == "a"
    assert "0.500" in overlap["message"]
    assert any(i["code"] == "time_range_invalid" and i["segment_id"] == "c" for i in issues)


def test_check_timeline_detects_missing_voice_and_empty_text():
    issues = timing.check_timeline([_seg("a", voice_id=None, text="  ")])
    codes = {i["code"] for i in issues}
    assert {"voice_missing", "text_empty"} <= codes


def test_check_timeline_allows_touching_boundaries():
    segs = [_seg("a", start=0.0, end=1.0, order=0), _seg("b", start=1.0, end=2.0, order=1)]
    assert timing.check_timeline(segs) == []


# --------------------------------------------------------------------------- fit advisory
def test_fit_advisory_feasible_and_infeasible():
    text = "今天天气真不错，我们一起去公园散步吧。"  # natural ~ 17/4.2 + 2 punctuation
    natural = timing.estimate_speech_duration(text)
    ok = timing.fit_advisory("s1", text, 0.0, natural + 0.5, speed=1.0)
    assert ok["feasible"] is True
    assert ok["natural_duration"] == pytest.approx(natural, abs=0.002)
    assert ok["expected_rate"] <= 1.0 + 1e-6

    bad = timing.fit_advisory("s2", text, 0.0, 1.0, speed=1.0)
    assert bad["feasible"] is False
    assert bad["suggested_min_duration"] == pytest.approx(natural / 1.35, abs=0.01)
    assert "建议" in bad["message"]
    # The suggested duration must make the window feasible again.
    fixed = timing.fit_advisory("s2", text, 0.0, 1.0 + bad["suggested_min_duration"], speed=1.0)
    assert fixed["feasible"] is True


def test_fit_advisory_uses_user_speed_and_overrun_opt_in():
    text = "这是一段需要稍微加速才能放入目标时长的台词。"
    natural = timing.estimate_speech_duration(text)
    faster = timing.fit_advisory("s", text, 0.0, natural / 1.6, speed=1.3)
    # With 1.3x user speed the required extra correction is within the 1.35 limit.
    assert faster["feasible"] is True
    assert faster["expected_rate"] == pytest.approx(1.6 / 1.3, abs=0.02)

    # A window that only fails by a small margin becomes acceptable with allow_overrun.
    target = natural / 1.35 - 0.35
    strict = timing.fit_advisory("s", text, 0.0, target, speed=1.0, allow_overrun=False)
    assert strict["feasible"] is False
    lenient = timing.fit_advisory("s", text, 0.0, target, speed=1.0, allow_overrun=True)
    assert lenient["feasible"] is True


def test_fit_advisory_rejects_zero_target():
    adv = timing.fit_advisory("s", "你好", 1.0, 1.0, speed=1.0)
    assert adv["feasible"] is False
    assert adv["message"] == "目标时长必须大于 0 秒"
