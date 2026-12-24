"""Voice library endpoints: presets, cloning, preview, update, delete."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from .. import constants as C
from ..errors import NotFoundError
from ..models import VoiceProfile
from ..schemas import VoiceOut, VoiceUpdate
from ..services import voice_service
from ..services.presenters import voice_out
from ..services.storage import resolve_rel_path
from .deps import get_db, get_settings

router = APIRouter(prefix="/voices", tags=["voices"])


@router.get("", response_model=list[VoiceOut], summary="获取音色列表（预设 + 自定义）")
def list_voices(db: Session = Depends(get_db)):
    order = case((VoiceProfile.type == C.VOICE_PRESET, 0), else_=1)
    voices = list(
        db.scalars(select(VoiceProfile).order_by(order, VoiceProfile.created_at.desc(), VoiceProfile.name)).all()
    )
    # Presets in a stable, friendly order: warm female, clear male, young female, steady male.
    preset_order = {"温和女声": 0, "清晰男声": 1, "年轻女声": 2, "沉稳男声": 3}
    voices.sort(key=lambda v: (0, preset_order.get(v.name, 99)) if v.type == C.VOICE_PRESET else (1, -v.created_at.timestamp()))
    return [voice_out(v) for v in voices]


@router.post(
    "/clone",
    response_model=VoiceOut,
    status_code=status.HTTP_201_CREATED,
    summary="上传参考音频并创建克隆音色",
)
async def clone_voice(
    name: str = Form(..., min_length=1, max_length=60),
    consent_confirmed: bool = Form(False),
    delete_original: bool = Form(True),
    reference_text: str = Form(""),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    if len(reference_text.strip()) > 2000:
        from ..errors import ValidationAppError

        raise ValidationAppError("参考文本不能超过 2000 个字符。", "reference_text_too_long")
    voice, warnings = await voice_service.create_cloned_voice(
        db,
        settings,
        upload=file,
        name=name,
        consent_confirmed=consent_confirmed,
        delete_original=delete_original,
        reference_text=reference_text,
    )
    return voice_out(voice, warnings)


@router.put("/{voice_id}", response_model=VoiceOut, summary="重命名或修改参考文本")
def update_voice(
    voice_id: str,
    payload: VoiceUpdate,
    db: Session = Depends(get_db),
    settings=Depends(get_settings),
):
    data = payload.model_dump(exclude_unset=True)
    voice = voice_service.update_voice(db, settings, voice_id, **data)
    return voice_out(voice)


@router.delete("/{voice_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除自定义音色及其文件")
def delete_voice(voice_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    voice_service.delete_voice(db, settings, voice_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{voice_id}/preview", summary="试听音色参考音频")
def preview_voice(voice_id: str, db: Session = Depends(get_db), settings=Depends(get_settings)):
    voice = db.get(VoiceProfile, voice_id)
    if voice is None:
        raise NotFoundError("音色不存在或已被删除", "voice_not_found")
    path = resolve_rel_path(voice.reference_audio_path, settings)
    if path is None or not path.is_file():
        raise NotFoundError("参考音频文件不存在", "voice_audio_unavailable")
    return FileResponse(
        path,
        media_type="audio/wav",
        filename=f"voice_{voice.id[:8]}.wav",
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store"},
    )
