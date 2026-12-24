"""Path and filesystem helpers. All user-controlled paths are resolved below DATA_DIR."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from ..config import Settings
from ..errors import AppError, ValidationAppError


def data_root(settings: Settings) -> Path:
    return settings.resolved_data_dir.resolve()


def ensure_within_root(path: Path, settings: Settings) -> Path:
    root = data_root(settings)
    resolved = path.resolve()
    if resolved != root and root not in resolved.parents:
        raise AppError(400, "invalid_path", "非法文件路径")
    return resolved


def to_rel_path(path: Path | str, settings: Settings) -> str:
    resolved = ensure_within_root(Path(path), settings)
    return resolved.relative_to(data_root(settings)).as_posix()


def resolve_rel_path(rel_path: str | None, settings: Settings) -> Path | None:
    if not rel_path:
        return None
    candidate = Path(rel_path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise AppError(400, "invalid_path", "非法文件路径")
    target = (data_root(settings) / candidate).resolve()
    if target != data_root(settings) and data_root(settings) not in target.parents:
        raise AppError(400, "invalid_path", "非法文件路径")
    return target


def remove_file_if_exists(path: Path | None, settings: Settings) -> bool:
    if path is None:
        return False
    try:
        resolved = ensure_within_root(path, settings)
    except AppError:
        return False
    if resolved.is_file():
        resolved.unlink(missing_ok=True)
        return True
    return False


def remove_tree(path: Path | None, settings: Settings) -> bool:
    """Remove a directory only if it is strictly inside DATA_DIR."""
    if path is None:
        return False
    root = data_root(settings)
    try:
        resolved = path.resolve()
    except OSError:
        return False
    if resolved == root or root not in resolved.parents:
        return False
    if resolved.is_dir():
        shutil.rmtree(resolved, ignore_errors=True)
        return True
    return False


def sanitize_filename(name: str, fallback: str = "audio", max_length: int = 60) -> str:
    """Sanitize a display/download filename base (never used as an on-disk path)."""
    cleaned = re.sub(r"[\\/:*?\"<>|\r\n\t\x00-\x1f]", "", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = fallback
    return cleaned[:max_length].rstrip(" .") or fallback


def ensure_project_dirs(project_id: str, settings: Settings) -> dict[str, Path]:
    base = settings.projects_dir / project_id
    dirs = {
        "base": base,
        "segments": base / "segments",
        "work": base / "work",
        "mix": base / "mix",
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs


def ensure_voice_dir(voice_id: str, settings: Settings) -> Path:
    path = settings.voices_dir / voice_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_export_dir(project_id: str, settings: Settings) -> Path:
    path = settings.exports_dir / project_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def validate_upload_extension(filename: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in {".mp3", ".wav", ".m4a"}:
        raise ValidationAppError("仅支持上传 MP3、WAV 或 M4A 音频文件", "unsupported_file_type")
    return ext
