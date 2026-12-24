"""GPT-SoVITS provider placeholder reserved for future replacement.

Keep the same TTSProvider contract: implement `synthesize` against a local
GPT-SoVITS API and flip `health().ready` when GPT_SOVITS_URL is configured.
"""
from __future__ import annotations

from pathlib import Path

from ...config import Settings
from ...errors import AppError
from .base import BaseTTSProvider, ProviderHealth, TTSRequest, TTSResult


class GPTSoVITSProvider(BaseTTSProvider):
    name = "gpt_sovits"
    display_name = "GPT-SoVITS（预留）"
    is_mock = False
    model_id = "gpt-sovits-reserved"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def health(self) -> ProviderHealth:
        return ProviderHealth(
            name=self.name,
            display_name=self.display_name,
            ready=False,
            is_mock=False,
            loaded=False,
            message="GPT-SoVITS Provider 为后续替换方案预留，当前版本尚未接入推理实现。",
            model=self.model_id,
            device="unknown",
            details={"url_configured": bool(self.settings.gpt_sovits_url)},
            warnings=["请使用 cosyvoice3 或 mock Provider；GPT-SoVITS 仅保留接口位置。"],
        )

    def synthesize(self, request: TTSRequest, output_path: Path) -> TTSResult:
        raise AppError(
            501,
            "provider_not_implemented",
            "GPT-SoVITS Provider 尚未实现，请将 TTS_PROVIDER 设置为 cosyvoice3 或 mock。",
        )
