"""CosyVoice 3 zero-shot provider (lazy-loaded, optional dependency).

The model repository and weights live outside Git. Configure:
  COSYVOICE_REPO_DIR  - cloned FunAudioLLM/CosyVoice repository
  COSYVOICE_MODEL_DIR - downloaded Fun-CosyVoice3-0.5B-2512 directory
"""
from __future__ import annotations

import importlib.util
import inspect
import logging
import sys
import threading
import time
from pathlib import Path

import numpy as np

from ...config import Settings
from ...errors import AppError
from ..audio_processing import read_wav_pcm16, write_wav_pcm16
from .base import BaseTTSProvider, ProviderHealth, TTSRequest, TTSResult

logger = logging.getLogger(__name__)


class TTSInferenceError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(500, "tts_inference_failed", message)


class CosyVoice3Provider(BaseTTSProvider):
    name = "cosyvoice3"
    display_name = "CosyVoice 3 零样本克隆"
    is_mock = False
    model_id = "Fun-CosyVoice3-0.5B-2512"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model = None
        self._load_seconds = 0.0
        self._lock = threading.Lock()
        self._load_error: str | None = None
        self._device = "unknown"
        self._model_loaded = False
        # CosyVoice 3 expects the <|endofprompt|> token in prompt_text (see upstream CosyVoice3LM).
        self._needs_endofprompt = False

    # ------------------------------------------------------------------ status
    def _paths(self) -> tuple[Path | None, Path | None]:
        repo = self.settings.cosyvoice_repo_dir
        model = self.settings.cosyvoice_model_dir
        return (
            repo.expanduser().resolve() if repo else None,
            model.expanduser().resolve() if model else None,
        )

    def _detect_device(self) -> str:
        try:
            import torch  # type: ignore

            if torch.cuda.is_available():
                return "cuda"
        except Exception:  # pragma: no cover - optional dependency
            pass
        return "cpu"

    def health(self) -> ProviderHealth:
        repo, model = self._paths()
        warnings: list[str] = []
        issues: list[str] = []
        if repo is None:
            issues.append("未配置 COSYVOICE_REPO_DIR")
        elif not repo.is_dir():
            issues.append("CosyVoice 代码目录不存在")
        elif not (repo / "cosyvoice" / "cli" / "cosyvoice.py").is_file():
            issues.append("CosyVoice 代码目录结构不完整（缺少 cosyvoice/cli/cosyvoice.py）")
        if model is None:
            issues.append("未配置 COSYVOICE_MODEL_DIR")
        elif not model.is_dir():
            issues.append("CosyVoice 3 模型目录不存在，请运行模型下载脚本")
        elif not any(model.glob("*.pt")) and not any(model.glob("*.safetensors")):
            issues.append("模型目录中未找到权重文件（*.pt / *.safetensors）")
        if self._load_error:
            issues.append(self._load_error)
        device = self._device if self._device != "unknown" else self._detect_device()
        ready = not issues
        if not ready:
            warnings.append("CosyVoice 3 尚未就绪；可按 README 运行 scripts/check_env.py 与 scripts/download_models.py。")
        return ProviderHealth(
            name=self.name,
            display_name=self.display_name,
            ready=ready,
            is_mock=False,
            loaded=self._model_loaded,
            message="; ".join(issues) if issues else "CosyVoice 3 已就绪",
            model=self.model_id,
            device=device,
            details={
                "repo_configured": repo is not None,
                "model_configured": model is not None,
                "load_seconds": round(self._load_seconds, 3) if self._model_loaded else None,
            },
            warnings=warnings,
        )

    # ------------------------------------------------------------------ loading
    def _load(self):
        with self._lock:
            if self._model is not None:
                return self._model
            health = self.health()
            if not health.ready:
                raise AppError(503, "provider_not_ready", "CosyVoice 3 模型未就绪：" + health.message)
            repo, model_dir = self._paths()
            assert repo is not None and model_dir is not None
            # CosyVoice imports `matcha.*` from its bundled Matcha-TTS submodule.
            for extra in (repo, repo / "third_party" / "Matcha-TTS"):
                if extra.is_dir() and str(extra) not in sys.path:
                    sys.path.insert(0, str(extra))
            started = time.perf_counter()
            self._device = self._detect_device()
            try:
                model = self._instantiate(repo, model_dir)
            except Exception as exc:  # noqa: BLE001
                self._load_error = f"CosyVoice 模型加载失败：{type(exc).__name__}"
                logger.exception("Failed to load CosyVoice model")
                raise AppError(
                    503,
                    "model_load_failed",
                    "CosyVoice 3 模型加载失败，请检查模型文件是否完整、CUDA/PyTorch 版本是否匹配，并查看后端日志。",
                ) from exc
            self._model = model
            self._model_loaded = True
            self._install_prompt_cache(model)
            self._needs_endofprompt = (
                "cosyvoice3" in type(model).__name__.lower()
                or (model_dir / "cosyvoice3.yaml").is_file()
            )
            self._load_seconds = time.perf_counter() - started
            logger.info("CosyVoice model loaded in %.2fs on %s", self._load_seconds, self._device)
            return model

    def _install_prompt_cache(self, model) -> None:
        """Memoize prompt feature extraction per reference clip.

        CosyVoice re-extracts the prompt speaker embedding, speech tokens and mel features
        on every call (and even once per long-text chunk). These only depend on the
        reference WAV, so caching them removes ~1.5-2 s from every request after the first
        and is a major win for multi-segment projects using the same voice.
        """
        frontend = getattr(model, "frontend", None)
        if frontend is None or not all(
            hasattr(frontend, name)
            for name in ("_extract_speech_feat", "_extract_speech_token", "_extract_spk_embedding")
        ):
            return
        cache: dict[tuple[str, int, int], dict] = {}
        key_order: list[tuple[str, int, int]] = []
        lock = threading.Lock()
        max_entries = 16

        def prompt_key(prompt_wav) -> tuple[str, int, int] | None:
            try:
                path = Path(str(prompt_wav)).resolve()
                stat = path.stat()
            except Exception:  # noqa: BLE001
                return None
            return (str(path), stat.st_mtime_ns, stat.st_size)

        def clone(value):
            if hasattr(value, "clone"):
                return value.clone()
            if isinstance(value, tuple):
                return tuple(clone(item) for item in value)
            if isinstance(value, list):
                return [clone(item) for item in value]
            return value

        for method_name in ("_extract_speech_feat", "_extract_speech_token", "_extract_spk_embedding"):
            original = getattr(frontend, method_name)

            def make_wrapper(original=original, method_name=method_name):
                def wrapped(prompt_wav, *args, **kwargs):
                    key = prompt_key(prompt_wav)
                    if key is None:
                        return original(prompt_wav, *args, **kwargs)
                    with lock:
                        entry = cache.get(key)
                        if entry is not None and method_name in entry:
                            return clone(entry[method_name])
                    value = original(prompt_wav, *args, **kwargs)
                    with lock:
                        if key not in cache:
                            cache[key] = {}
                            key_order.append(key)
                            while len(key_order) > max_entries:
                                cache.pop(key_order.pop(0), None)
                        cache[key][method_name] = clone(value)
                    return value

                return wrapped

            setattr(frontend, method_name, make_wrapper())

    def _instantiate(self, repo: Path, model_dir: Path):
        model_dir_str = str(model_dir)
        # Newest upstream layout exposes AutoModel for CosyVoice2/3 families.
        try:
            from cosyvoice.cli.cosyvoice import AutoModel  # type: ignore
        except Exception:  # noqa: BLE001
            AutoModel = None  # type: ignore
        if AutoModel is not None:
            kwargs = {"model_dir": model_dir_str}
            try:
                sig = inspect.signature(AutoModel.__init__)
                params = sig.parameters
                for key, value in (
                    ("load_jit", self.settings.cosyvoice_load_jit),
                    ("load_trt", self.settings.cosyvoice_load_trt),
                    ("fp16", self.settings.cosyvoice_fp16 and self._device == "cuda"),
                ):
                    if key in params:
                        kwargs[key] = value
                # vllm is intentionally not enabled by default.
                if "load_vllm" in params:
                    kwargs["load_vllm"] = False
            except (TypeError, ValueError):
                pass
            logger.info("Loading CosyVoice via AutoModel (kwargs=%s)", sorted(kwargs.keys()))
            return AutoModel(**kwargs)
        # Older layout: explicit classes.
        from cosyvoice.cli.cosyvoice import CosyVoice2, CosyVoice3  # type: ignore

        for cls in (CosyVoice3, CosyVoice2):
            try:
                sig = inspect.signature(cls.__init__)
                params = sig.parameters
                kwargs = {}
                if "load_jit" in params:
                    kwargs["load_jit"] = self.settings.cosyvoice_load_jit
                if "load_trt" in params:
                    kwargs["load_trt"] = self.settings.cosyvoice_load_trt
                if "fp16" in params:
                    kwargs["fp16"] = self.settings.cosyvoice_fp16 and self._device == "cuda"
                logger.info("Loading CosyVoice via %s", cls.__name__)
                return cls(model_dir_str, **kwargs)
            except TypeError:
                continue
        raise RuntimeError("CosyVoice entry point not found in repository")

    # ------------------------------------------------------------------ synthesis
    def synthesize(self, request: TTSRequest, output_path: Path) -> TTSResult:
        if not request.text or not request.text.strip():
            raise TTSInferenceError("合成文本不能为空")
        if request.reference_audio_path is None or not Path(request.reference_audio_path).is_file():
            raise AppError(422, "reference_audio_missing", "该音色缺少参考音频，请重新创建或选择其他音色。")
        ref_text = (request.reference_text or "").strip()
        if not ref_text:
            raise AppError(
                422,
                "reference_text_missing",
                "该音色缺少参考文本。请先在音色管理中填写并确认参考音频对应的文字后重试。",
            )

        was_loaded = self._model is not None
        load_started = time.perf_counter()
        model = self._load()
        load_elapsed = 0.0 if was_loaded else (time.perf_counter() - load_started)
        synth_started = time.perf_counter()
        sample_rate = int(getattr(model, "sample_rate", 24000) or 24000)
        try:
            # CosyVoice's frontend loads the prompt clip itself from a path (and resamples
            # to 16 kHz / 24 kHz for the speaker encoder, speech tokenizer and mel features).
            prompt_wav = str(Path(request.reference_audio_path).resolve())
            kwargs: dict = {"stream": False}
            try:
                sig = inspect.signature(model.inference_zero_shot)
                if "speed" in sig.parameters:
                    kwargs["speed"] = 1.0
            except (TypeError, ValueError):
                pass
            chunks: list[np.ndarray] = []
            prompt_text = ref_text
            if self._needs_endofprompt and "<|endofprompt|>" not in prompt_text:
                prompt_text = "You are a helpful assistant.<|endofprompt|>" + ref_text
            for result in model.inference_zero_shot(request.text, prompt_text, prompt_wav, **kwargs):
                if isinstance(result, dict):
                    speech = result.get("tts_speech")
                else:
                    speech = result
                if speech is None:
                    continue
                if hasattr(speech, "detach"):
                    arr = speech.detach().float().cpu().numpy()
                else:
                    arr = np.asarray(speech, dtype=np.float32)
                chunks.append(arr.reshape(-1))
            if not chunks:
                raise RuntimeError("model returned no audio")
            audio = np.concatenate(chunks)
            if audio.size == 0 or float(np.max(np.abs(audio))) < 1e-6:
                raise RuntimeError("model returned silent audio")
        except AppError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("CosyVoice inference failed (voice_id=%s)", request.voice_id)
            raise TTSInferenceError(
                "CosyVoice 推理失败，请检查参考音频是否清晰、模型显存是否充足，并查看后端日志。"
            ) from exc

        output_path.parent.mkdir(parents=True, exist_ok=True)
        audio = np.clip(audio, -1.0, 1.0).astype(np.float32)
        write_wav_pcm16(output_path, audio, sample_rate)
        synth_elapsed = time.perf_counter() - synth_started
        duration = len(audio) / float(sample_rate)
        device = self._detect_device()
        return TTSResult(
            audio_path=output_path,
            sample_rate=sample_rate,
            duration=round(duration, 3),
            provider=self.name,
            model=self.model_id,
            load_seconds=round(load_elapsed, 3),
            synth_seconds=round(synth_elapsed, 3),
            rtf=round(synth_elapsed / max(duration, 1e-6), 3),
            device=device,
            extras={"cosyvoice_sample_rate": sample_rate},
        )
