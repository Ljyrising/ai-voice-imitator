"""Temporary file cleanup (TTL based). Never touches DB-referenced voice/project assets."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from ..config import Settings
from ..schemas import CleanupResponse
from .storage import remove_tree, resolve_rel_path  # noqa: F401

logger = logging.getLogger(__name__)


def _is_old(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except OSError:
        return False


def cleanup_temp_files(settings: Settings, older_than_hours: float | None = None) -> CleanupResponse:
    """Remove stale files under DATA_DIR/tmp and DATA_DIR/projects/*/work.

    Only files older than the retention window are removed. Active files being
    written by a running job are protected by the TTL window.
    """
    settings.ensure_dirs()
    hours = settings.temp_retention_hours if older_than_hours is None else older_than_hours
    cutoff = time.time() - max(0.0, hours) * 3600.0
    removed_files = 0
    removed_dirs = 0
    removed_bytes = 0

    tmp_root = settings.uploads_dir.resolve()
    if tmp_root.is_dir():
        for entry in list(tmp_root.iterdir()):
            try:
                if entry.is_dir():
                    # Work directories: remove only when stale themselves.
                    newest = entry.stat().st_mtime
                    total = 0
                    for child in entry.rglob("*"):
                        if child.is_file():
                            newest = max(newest, child.stat().st_mtime)
                    if newest < cutoff:
                        total = sum(c.stat().st_size for c in entry.rglob("*") if c.is_file())
                        if remove_tree(entry, settings):
                            removed_dirs += 1
                            removed_files += 1
                            removed_bytes += total
                elif _is_old(entry, cutoff):
                    size = entry.stat().st_size
                    entry.unlink(missing_ok=True)
                    removed_files += 1
                    removed_bytes += size
            except OSError:
                continue

    projects_root = settings.projects_dir.resolve()
    if projects_root.is_dir():
        for work_dir in projects_root.glob("*/work"):
            if not work_dir.is_dir():
                continue
            for entry in list(work_dir.iterdir()):
                try:
                    if entry.is_dir():
                        if not _is_old(entry, cutoff):
                            continue
                        size = sum(c.stat().st_size for c in entry.rglob("*") if c.is_file())
                        if remove_tree(entry, settings):
                            removed_dirs += 1
                            removed_bytes += size
                    elif _is_old(entry, cutoff):
                        size = entry.stat().st_size
                        entry.unlink(missing_ok=True)
                        removed_files += 1
                        removed_bytes += size
                except OSError:
                    continue
    if removed_files or removed_dirs:
        logger.info(
            "Temp cleanup removed %d files, %d dirs, %.1f KB", removed_files, removed_dirs, removed_bytes / 1024.0
        )
    return CleanupResponse(removed_files=removed_files, removed_dirs=removed_dirs, removed_bytes=removed_bytes)
