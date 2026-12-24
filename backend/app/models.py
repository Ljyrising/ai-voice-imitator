"""SQLAlchemy ORM models."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .constants import (
    JOB_QUEUED,
    SEGMENT_DRAFT,
    VOICE_CLONED,
)
from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    total_duration: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latest_mix_asset_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    segments: Mapped[list["DialogueSegment"]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="DialogueSegment.sort_order",
        passive_deletes=True,
    )
    jobs: Mapped[list["GenerationJob"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )
    assets: Mapped[list["AudioAsset"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", passive_deletes=True
    )


class VoiceProfile(Base):
    __tablename__ = "voice_profiles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False, default=VOICE_CLONED)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    scenario: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    reference_audio_path: Mapped[str] = mapped_column(String(500), nullable=False)
    original_audio_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reference_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    speaker_embedding_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    consent_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    delete_original_after_generation: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sample_duration: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    segments: Mapped[list["DialogueSegment"]] = relationship(back_populates="voice")


class DialogueSegment(Base):
    __tablename__ = "dialogue_segments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    speaker_name: Mapped[str] = mapped_column(String(60), default="旁白", nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    voice_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("voice_profiles.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    start_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    speed: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    volume: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    emotion: Mapped[str | None] = mapped_column(String(32), nullable=True, default="neutral")
    allow_overrun: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=SEGMENT_DRAFT, nullable=False)
    generated_audio_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    actual_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    generation_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    project: Mapped["Project"] = relationship(back_populates="segments")
    voice: Mapped["VoiceProfile | None"] = relationship(back_populates="segments")


class GenerationJob(Base):
    __tablename__ = "generation_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), default=JOB_QUEUED, nullable=False, index=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    current_step: Mapped[str] = mapped_column(String(80), default="排队中", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_type: Mapped[str] = mapped_column(String(16), default="project", nullable=False)
    target_segment_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    failed_segment_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    current_segment_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_segment_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_segments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="mock", nullable=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rq_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_asset_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    retry_of: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped["Project"] = relationship(back_populates="jobs")


class AudioAsset(Base):
    __tablename__ = "audio_assets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), default="export", nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    format: Mapped[str] = mapped_column(String(16), nullable=False)
    duration: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="assets")
