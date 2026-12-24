"""Application settings. Every path and secret is configurable through env vars."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "AI 声音模仿器"
    app_version: str = "1.0.0"
    api_prefix: str = "/api"
    debug: bool = False
    log_level: str = "INFO"

    # Storage
    data_dir: Path = Field(default_factory=lambda: BACKEND_DIR / "data")
    database_url: str | None = None

    # Task queue: "inline" (no Redis needed, local dev/tests) or "rq" (Redis + RQ worker)
    task_backend: Literal["inline", "rq"] = "inline"
    redis_url: str | None = None
    queue_name: str = "tts-generation"
    inline_workers: int = 2
    cleanup_interval_minutes: int = 60
    temp_retention_hours: int = 24

    # TTS
    tts_provider: Literal["mock", "cosyvoice3", "gpt_sovits"] = "mock"
    cosyvoice_repo_dir: Path | None = None
    cosyvoice_model_dir: Path | None = None
    cosyvoice_fp16: bool = True
    cosyvoice_load_jit: bool = False
    cosyvoice_load_trt: bool = False
    gpt_sovits_url: str | None = None
    mock_delay_seconds: float = 0.0

    # Audio processing
    sample_rate: int = 24000
    reference_sample_rate: int = 16000
    ffmpeg_binary: str | None = None
    ffprobe_binary: str | None = None
    ffmpeg_timeout_seconds: int = 120

    # Uploads / ASR
    max_upload_mb: int = 30
    min_reference_seconds: float = 5.0
    max_reference_seconds: float = 60.0
    recommended_reference_seconds: float = 15.0
    target_reference_seconds: float = 10.0
    asr_enabled: bool = True
    asr_model: str = "small"
    asr_device: str = "cpu"
    asr_compute_type: str = "int8"
    asr_language: str | None = None
    hf_endpoint: str = "https://hf-mirror.com"

    # Limits
    max_project_name_length: int = 100
    max_segment_text_length: int = 2000
    max_import_chars: int = 30000
    max_segments_per_project: int = 300
    max_total_duration_seconds: float = 7200.0
    speed_min: float = 0.75
    speed_max: float = 1.35
    volume_min: float = 0.1
    volume_max: float = 2.0
    atempo_min: float = 0.75
    atempo_max: float = 1.35

    # Web
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator(
        "cosyvoice_repo_dir", "cosyvoice_model_dir", "data_dir", mode="before"
    )
    @classmethod
    def _blank_to_none_path(cls, value):
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("cosyvoice_repo_dir", "cosyvoice_model_dir", mode="after")
    @classmethod
    def _expand_path(cls, value: Path | None) -> Path | None:
        """Relative model/code paths are resolved against the project root, so the
        same .env works from backend/, frontend/ or the repository root."""
        if value is None:
            return None
        path = value.expanduser()
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path.resolve()

    @property
    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir).expanduser()
        if not path.is_absolute():
            path = (BACKEND_DIR / path).resolve()
        return path

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_path = (self.resolved_data_dir / "app.db").as_posix()
        return f"sqlite:///{db_path}"

    @property
    def uploads_dir(self) -> Path:
        return self.resolved_data_dir / "tmp"

    @property
    def voices_dir(self) -> Path:
        return self.resolved_data_dir / "voices"

    @property
    def projects_dir(self) -> Path:
        return self.resolved_data_dir / "projects"

    @property
    def cache_dir(self) -> Path:
        return self.resolved_data_dir / "cache"

    @property
    def exports_dir(self) -> Path:
        return self.resolved_data_dir / "exports"

    @property
    def presets_dir(self) -> Path:
        return self.resolved_data_dir / "presets"

    @property
    def models_dir(self) -> Path:
        return self.resolved_data_dir / "models"

    def ensure_dirs(self) -> None:
        for path in (
            self.resolved_data_dir,
            self.uploads_dir,
            self.voices_dir,
            self.projects_dir,
            self.cache_dir,
            self.exports_dir,
            self.presets_dir,
            self.models_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    @property
    def is_mock(self) -> bool:
        return self.tts_provider == "mock"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
