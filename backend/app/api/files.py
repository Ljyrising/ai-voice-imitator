"""File download / inline streaming with path-traversal protection."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..errors import NotFoundError
from ..models import AudioAsset
from ..services.storage import resolve_rel_path
from .deps import get_db, get_settings

router = APIRouter(prefix="/files", tags=["files"])

_MEDIA_TYPES = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "srt": "application/x-subrip; charset=utf-8",
}


@router.get("/{asset_id}", summary="下载或内联播放导出文件")
def get_file(
    asset_id: str,
    inline: bool = Query(default=False, description="true 时以内联方式返回（用于播放）"),
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    asset = db.get(AudioAsset, asset_id)
    if asset is None:
        raise NotFoundError("文件不存在或已过期", "file_not_found")
    path: Path | None = resolve_rel_path(asset.file_path, settings)
    if path is None or not path.is_file():
        raise NotFoundError("文件已被清理或不存在", "file_not_found")
    media_type = _MEDIA_TYPES.get(asset.format, "application/octet-stream")
    filename = asset.filename or f"{asset.id}.{asset.format}"
    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        content_disposition_type="inline" if inline else "attachment",
        headers={"Cache-Control": "no-store"},
    )
