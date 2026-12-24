"""Pydantic request/response schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import constants as C


def _strip_required(value: str, field_label: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_label}不能为空")
    value = value.strip()
    if len(value) > max_len:
        raise ValueError(f"{field_label}不能超过 {max_len} 个字符")
    return value


# --------------------------------------------------------------------------- Projects
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return _strip_required(v, "项目名称", 100)

    @field_validator("description")
    @classmethod
    def _desc(cls, v: str) -> str:
        return (v or "").strip()


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _strip_required(v, "项目名称", 100)

    @field_validator("description")
    @classmethod
    def _desc(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    total_duration: float
    latest_mix_asset_id: str | None = None
    created_at: datetime
    updated_at: datetime
    segment_count: int = 0
    ready_count: int = 0
    latest_mix_url: str | None = None


class ProjectDetailOut(ProjectOut):
    segments: list["SegmentOut"] = Field(default_factory=list)
    latest_job: "JobOut | None" = None


class ProjectSegmentsResponse(BaseModel):
    project: ProjectOut
    segments: list["SegmentOut"] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- Segments
class SegmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    speaker_name: str
    text: str
    voice_id: str | None
    start_time: float
    end_time: float
    speed: float
    volume: float
    emotion: str | None
    allow_overrun: bool
    sort_order: int
    status: str
    generated_audio_path: str | None = None
    actual_duration: float | None = None
    error_message: str | None = None
    generation_meta: dict | None = None
    created_at: datetime
    updated_at: datetime
    audio_url: str | None = None


class SegmentCreate(BaseModel):
    speaker_name: str = Field(default="旁白", max_length=60)
    text: str = Field(min_length=1, max_length=2000)
    voice_id: str | None = None
    start_time: float = Field(default=0.0, ge=0)
    end_time: float | None = Field(default=None, gt=0)
    speed: float = Field(default=1.0, ge=0.75, le=1.35)
    volume: float = Field(default=1.0, ge=0.1, le=2.0)
    emotion: str | None = Field(default="neutral", max_length=32)
    allow_overrun: bool = False

    @field_validator("speaker_name")
    @classmethod
    def _speaker(cls, v: str) -> str:
        v = (v or "").strip()
        return v[:60] if v else "旁白"

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        return _strip_required(v, "台词", 2000)

    @field_validator("voice_id", mode="before")
    @classmethod
    def _voice(cls, v):
        return v or None

    @field_validator("emotion", mode="before")
    @classmethod
    def _emotion(cls, v):
        if isinstance(v, str):
            return v.strip() or None
        return v


class SegmentUpdate(BaseModel):
    speaker_name: str | None = Field(default=None, max_length=60)
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    voice_id: str | None = None
    start_time: float | None = Field(default=None, ge=0)
    end_time: float | None = Field(default=None, gt=0)
    speed: float | None = Field(default=None, ge=0.75, le=1.35)
    volume: float | None = Field(default=None, ge=0.1, le=2.0)
    emotion: str | None = Field(default=None, max_length=32)
    allow_overrun: bool | None = None

    @field_validator("speaker_name")
    @classmethod
    def _speaker(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v[:60] if v else "旁白"

    @field_validator("text")
    @classmethod
    def _text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _strip_required(v, "台词", 2000)

    @field_validator("voice_id", mode="before")
    @classmethod
    def _voice(cls, v):
        if isinstance(v, str):
            return v.strip() or None
        return v

    @field_validator("emotion", mode="before")
    @classmethod
    def _emotion(cls, v):
        if isinstance(v, str):
            return v.strip() or None
        return v


class SegmentOutWithProject(SegmentOut):
    pass


class ImportRequest(BaseModel):
    text: str = Field(min_length=1, max_length=30000)
    replace_existing: bool = False
    auto_layout: bool = True
    total_duration: float | None = Field(default=None, gt=0, le=7200)
    gap: float = Field(default=0.15, ge=0, le=10)
    default_voice_id: str | None = None
    role_voice_map: dict[str, str] = Field(default_factory=dict)

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("导入文本不能为空")
        return v


class ImportResponse(BaseModel):
    project: ProjectOut
    segments: list[SegmentOut]
    warnings: list[str] = Field(default_factory=list)
    parsed_count: int = 0


class AutoLayoutRequest(BaseModel):
    total_duration: float = Field(gt=0, le=7200)
    gap: float = Field(default=0.0, ge=0, le=10)
    min_duration: float = Field(default=0.8, ge=0.2, le=10)


class AutoLayoutResponse(BaseModel):
    project: ProjectOut
    segments: list[SegmentOut]
    warnings: list[str] = Field(default_factory=list)


class RoleVoiceBindRequest(BaseModel):
    mapping: dict[str, str] = Field(default_factory=dict)


class ReorderRequest(BaseModel):
    segment_ids: list[str] = Field(min_length=1)


class FitAdvisory(BaseModel):
    segment_id: str
    natural_duration: float
    target_duration: float
    expected_rate: float
    feasible: bool
    suggested_min_duration: float | None = None
    message: str | None = None


class ValidationIssue(BaseModel):
    segment_id: str | None = None
    code: str
    message: str


class TimelineValidationOut(BaseModel):
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    advisories: list[FitAdvisory] = Field(default_factory=list)
    total_duration: float = 0.0


# --------------------------------------------------------------------------- Voices
class VoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    type: str
    description: str
    scenario: str = ""
    reference_text: str
    consent_confirmed: bool
    delete_original_after_generation: bool = True
    sample_duration: float
    created_at: datetime
    preview_url: str | None = None
    warnings: list[str] = Field(default_factory=list)


class VoiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=500)
    reference_text: str | None = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _strip_required(v, "音色名称", 60)

    @field_validator("description", "reference_text")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v


# --------------------------------------------------------------------------- Jobs
class GenerateRequest(BaseModel):
    segment_ids: list[str] | None = None
    force: bool = False


class GenerateSegmentRequest(BaseModel):
    force: bool = True


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    status: str
    progress: float
    current_step: str
    error_message: str | None = None
    job_type: str
    target_segment_ids: list[str] = Field(default_factory=list)
    failed_segment_ids: list[str] = Field(default_factory=list)
    current_segment_id: str | None = None
    current_segment_index: int = 0
    total_segments: int = 0
    provider: str
    result_asset_id: str | None = None
    metrics: dict | None = None
    retry_of: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    step_label: str | None = None


# --------------------------------------------------------------------------- Assets / export
class ExportRequest(BaseModel):
    format: Literal["mp3", "wav", "srt", "all"] = "all"


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    kind: str
    format: str
    duration: float
    file_size: int
    filename: str
    created_at: datetime
    download_url: str | None = None
    inline_url: str | None = None


class ExportResponse(BaseModel):
    project_id: str
    project_name: str
    files: list[AssetOut]


# --------------------------------------------------------------------------- Health
class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    app: str
    version: str
    provider: str
    provider_name: str
    provider_ready: bool
    is_mock: bool
    model_loaded: bool
    ffmpeg: dict
    ffprobe: dict
    redis: dict
    gpu: dict
    asr: dict
    task_backend: str
    warnings: list[str] = Field(default_factory=list)
    capabilities: dict = Field(default_factory=dict)
    timestamp: datetime


class CleanupResponse(BaseModel):
    removed_files: int
    removed_dirs: int
    removed_bytes: int


ProjectDetailOut.model_rebuild()
ProjectSegmentsResponse.model_rebuild()
