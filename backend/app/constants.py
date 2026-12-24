"""Shared constants and status values."""
from __future__ import annotations

# Segment lifecycle
SEGMENT_DRAFT = "draft"
SEGMENT_QUEUED = "queued"
SEGMENT_GENERATING = "generating"
SEGMENT_READY = "ready"
SEGMENT_STALE = "stale"
SEGMENT_FAILED = "failed"
SEGMENT_CANCELLED = "cancelled"
ACTIVE_SEGMENT_STATUSES = {SEGMENT_QUEUED, SEGMENT_GENERATING}

# Job lifecycle
JOB_QUEUED = "queued"
JOB_PREPROCESSING = "preprocessing"
JOB_GENERATING = "generating"
JOB_MIXING = "mixing"
JOB_COMPLETED = "completed"
JOB_FAILED = "failed"
JOB_CANCELLED = "cancelled"
ACTIVE_JOB_STATUSES = {JOB_QUEUED, JOB_PREPROCESSING, JOB_GENERATING, JOB_MIXING}
TERMINAL_JOB_STATUSES = {JOB_COMPLETED, JOB_FAILED, JOB_CANCELLED}

VOICE_PRESET = "preset"
VOICE_CLONED = "cloned"

ASSET_MIX = "mix"
ASSET_EXPORT = "export"
ASSET_SEGMENT = "segment"

ALLOWED_UPLOAD_EXTENSIONS = {".mp3", ".wav", ".m4a"}
ALLOWED_CONTAINERS = {
    ".mp3": {"mp3"},
    ".wav": {"wav"},
    ".m4a": {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"},
}

EMOTION_OPTIONS = [
    "neutral",
    "gentle",
    "cheerful",
    "sad",
    "angry",
    "calm",
    "excited",
    "whisper",
]
EMOTION_LABELS = {
    "neutral": "自然",
    "gentle": "温柔",
    "cheerful": "愉快",
    "sad": "低落",
    "angry": "生气",
    "calm": "平静",
    "excited": "兴奋",
    "whisper": "轻声",
}

JOB_STEP_LABELS = {
    JOB_QUEUED: "排队中",
    JOB_PREPROCESSING: "预处理中",
    JOB_GENERATING: "生成中",
    JOB_MIXING: "混音中",
    JOB_COMPLETED: "已完成",
    JOB_FAILED: "失败",
    JOB_CANCELLED: "已取消",
}

SEGMENT_STATUS_LABELS = {
    SEGMENT_DRAFT: "未生成",
    SEGMENT_QUEUED: "排队中",
    SEGMENT_GENERATING: "生成中",
    SEGMENT_READY: "已生成",
    SEGMENT_STALE: "待更新",
    SEGMENT_FAILED: "失败",
    SEGMENT_CANCELLED: "已取消",
}

AI_AUDIO_MARKER = "AI 生成语音"
EXPORT_SAMPLE_RATE = 24000
