"""Environment doctor for the AI 声音模仿器 backend.

Checks Python, core packages, FFmpeg/ffprobe, Redis, GPU/PyTorch, the CosyVoice
source tree and model weights, and reports concrete remediation steps.

Usage:
    python scripts/check_env.py            # human readable report
    python scripts/check_env.py --json     # machine readable
Exit code is 0 when no blocking issue is found for the configured provider.
"""
from __future__ import annotations

import argparse
import importlib
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.services.audio_processing import (  # noqa: E402
    resolve_ffmpeg,
    resolve_ffprobe,
    tool_version,
)
from scripts.download_models import REQUIRED_FILES  # noqa: E402

OK = "ok"
WARN = "warn"
FAIL = "fail"

RESET = "\033[0m"
COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m"}


class Report:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, area: str, status: str, title: str, detail: str = "", fix: str = "") -> None:
        self.items.append({"area": area, "status": status, "title": title, "detail": detail, "fix": fix})

    def blocking_failures(self) -> list[dict]:
        return [i for i in self.items if i["status"] == FAIL and i.get("blocking", True)]

    def render(self) -> None:
        current = None
        for item in self.items:
            if item["area"] != current:
                current = item["area"]
                print(f"\n== {current} ==")
            color = COLORS[item["status"]]
            label = {OK: " OK ", WARN: "WARN", FAIL: "FAIL"}[item["status"]]
            line = f"[{color}{label}{RESET}] {item['title']}"
            if item["detail"]:
                line += f" — {item['detail']}"
            print(line)
            if item["fix"] and item["status"] != OK:
                print(f"        → {item['fix']}")


def _pkg_version(name: str) -> str | None:
    try:
        module = importlib.import_module(name)
    except Exception:  # noqa: BLE001
        return None
    return getattr(module, "__version__", "installed")


def check_python(rep: Report) -> None:
    version = sys.version_info
    detail = f"{version.major}.{version.minor}.{version.micro} ({sys.executable})"
    if (version.major, version.minor) >= (3, 11):
        rep.add("Python", OK, "Python 版本", detail)
    else:
        rep.add("Python", FAIL, "Python 版本过低", detail, "请安装 Python 3.11 并重新创建虚拟环境。")

    for module, required in (
        ("fastapi", True),
        ("uvicorn", True),
        ("sqlalchemy", True),
        ("pydantic", True),
        ("numpy", True),
        ("multipart", True),
        ("httpx", True),
    ):
        ver = _pkg_version(module)
        if ver:
            rep.add("Python", OK, f"依赖 {module}", ver)
        else:
            rep.add(
                "Python",
                FAIL if required else WARN,
                f"缺少依赖 {module}",
                "",
                "pip install -r requirements.txt",
            )
    # These are only required for the rq / real-ASR modes.
    for module in ("redis", "rq", "faster_whisper"):
        ver = _pkg_version(module)
        rep.add("Python", OK if ver else WARN, f"可选依赖 {module}", ver or "未安装")


def check_ffmpeg(rep: Report, settings: Settings) -> None:
    ffmpeg = resolve_ffmpeg(settings)
    ffprobe = resolve_ffprobe(settings)
    if ffmpeg:
        rep.add("FFmpeg", OK, "ffmpeg", f"{ffmpeg} ({tool_version(ffmpeg) or 'version unknown'})")
    else:
        rep.add(
            "FFmpeg",
            FAIL,
            "未找到 ffmpeg",
            "",
            "安装 FFmpeg 并加入 PATH，或把便携版解压到 tools/ffmpeg-*/bin/，或设置 FFMPEG_BINARY。",
        )
    if ffprobe:
        rep.add("FFmpeg", OK, "ffprobe", f"{ffprobe} ({tool_version(ffprobe) or 'version unknown'})")
    else:
        rep.add("FFmpeg", FAIL, "未找到 ffprobe", "", "ffprobe 与 ffmpeg 同包分发，设置 FFPROBE_BINARY 或加入 PATH。")


def check_redis(rep: Report, settings: Settings) -> None:
    if not settings.redis_url:
        status = WARN if settings.task_backend == "rq" else OK
        rep.add(
            "Redis",
            status,
            "未配置 REDIS_URL",
            f"TASK_BACKEND={settings.task_backend}",
            "使用 RQ 队列需设置 REDIS_URL（例如 redis://localhost:6379/0）；本地单进程可用 TASK_BACKEND=inline。",
        )
        return
    from urllib.parse import urlparse

    parsed = urlparse(settings.redis_url)
    host, port = parsed.hostname or "localhost", parsed.port or 6379
    try:
        with socket.create_connection((host, port), timeout=2):
            pass
    except OSError as exc:
        rep.add(
            "Redis",
            FAIL if settings.task_backend == "rq" else WARN,
            "Redis 不可达",
            f"{host}:{port} ({exc})",
            "启动 Redis（docker compose up -d redis 或本地 redis-server），或改用 TASK_BACKEND=inline。",
        )
        return
    rep.add("Redis", OK, "Redis 端口可达", f"{host}:{port}")


def check_torch(rep: Report) -> tuple[bool, bool]:
    try:
        import torch  # type: ignore
    except Exception as exc:  # noqa: BLE001
        rep.add("GPU / PyTorch", WARN, "未安装 PyTorch", str(exc), "pip install torch --index-url https://download.pytorch.org/whl/cu121")
        return False, False
    cuda_ok = bool(torch.cuda.is_available())
    rep.add("GPU / PyTorch", OK if cuda_ok else WARN, "PyTorch", f"{torch.__version__} (cuda build: {torch.version.cuda or 'cpu'})")
    if cuda_ok:
        try:
            name = torch.cuda.get_device_name(0)
            props = torch.cuda.get_device_properties(0)
            vram = props.total_memory / (1024 ** 3)
            rep.add("GPU / PyTorch", OK, "CUDA GPU", f"{name}, {vram:.1f} GB VRAM, compute {props.major}.{props.minor}")
            if vram < 7.0:
                rep.add(
                    "GPU / PyTorch",
                    WARN,
                    "显存偏小",
                    f"{vram:.1f} GB",
                    "fp16 模式约需 6–8 GB；若推理 OOM，关闭其它占用显卡的程序或使用 CPU 模式（较慢）。",
                )
        except Exception as exc:  # noqa: BLE001
            rep.add("GPU / PyTorch", WARN, "无法读取 GPU 信息", str(exc))
    else:
        rep.add(
            "GPU / PyTorch",
            WARN,
            "CUDA 不可用",
            "",
            "CPU 也可推理但速度较慢；如需 GPU 请安装 CUDA 12.1 版 PyTorch 并更新显卡驱动。",
        )
    # onnxruntime EP info is relevant for CosyVoice's speech tokenizer.
    try:
        import onnxruntime  # type: ignore

        providers = onnxruntime.get_available_providers()
        rep.add(
            "GPU / PyTorch",
            OK,
            "onnxruntime",
            f"{onnxruntime.__version__} providers={providers}",
        )
        if cuda_ok and "CUDAExecutionProvider" not in providers:
            rep.add(
                "GPU / PyTorch",
                WARN,
                "onnxruntime 无 CUDA EP",
                "speech tokenizer 将回退到 CPU 执行（首次编码参考音频稍慢，不影响功能）",
                "可选：安装与本机 CUDA/cuDNN 匹配的 onnxruntime-gpu，或保持 CPU 回退。",
            )
    except Exception as exc:  # noqa: BLE001
        rep.add("GPU / PyTorch", WARN, "未安装 onnxruntime", str(exc), "pip install onnxruntime")
    return True, cuda_ok


def check_cosyvoice_source(rep: Report, settings: Settings) -> bool:
    if not settings.cosyvoice_repo_dir:
        rep.add(
            "CosyVoice 源码",
            WARN,
            "未配置 COSYVOICE_REPO_DIR",
            "",
            "运行 python scripts/fetch_cosyvoice.py，并在 .env 设置 COSYVOICE_REPO_DIR。",
        )
        return False
    repo = Path(settings.cosyvoice_repo_dir).expanduser()
    if not repo.is_dir():
        rep.add("CosyVoice 源码", FAIL, "目录不存在", str(repo), "运行 python scripts/fetch_cosyvoice.py")
        return False
    key_files = [
        "cosyvoice/cli/cosyvoice.py",
        "cosyvoice/cli/frontend.py",
        "cosyvoice/flow/DiT/dit.py",
        "third_party/Matcha-TTS/matcha/utils/audio.py",
        "third_party/Matcha-TTS/matcha/hifigan/models.py",
    ]
    missing = [rel for rel in key_files if not (repo / rel).is_file()]
    if missing:
        rep.add(
            "CosyVoice 源码",
            FAIL,
            "源码不完整",
            "缺少: " + ", ".join(missing),
            "重新运行 python scripts/fetch_cosyvoice.py（会自动补齐并打兼容补丁）。",
        )
        return False
    rep.add("CosyVoice 源码", OK, "源码目录完整", str(repo))
    frontend = (repo / "cosyvoice" / "cli" / "frontend.py").read_text(encoding="utf-8", errors="ignore")
    if "_speech_tokenizer_providers" in frontend:
        rep.add("CosyVoice 源码", OK, "onnxruntime 兼容补丁已应用")
    else:
        rep.add(
            "CosyVoice 源码",
            WARN,
            "未应用 onnxruntime 兼容补丁",
            "纯 CPU 版 onnxruntime 下加载模型会报错",
            "重新运行 python scripts/fetch_cosyvoice.py 或手动参考 README 打补丁。",
        )
    return True


def check_model(rep: Report, settings: Settings) -> bool:
    if not settings.cosyvoice_model_dir:
        rep.add(
            "CosyVoice 模型",
            WARN,
            "未配置 COSYVOICE_MODEL_DIR",
            "",
            "运行 python scripts/download_models.py，并在 .env 设置 COSYVOICE_MODEL_DIR。",
        )
        return False
    model_dir = Path(settings.cosyvoice_model_dir).expanduser()
    if not model_dir.is_dir():
        rep.add("CosyVoice 模型", FAIL, "模型目录不存在", str(model_dir), "运行 python scripts/download_models.py")
        return False
    missing = []
    sizes = []
    for rel in REQUIRED_FILES:
        path = model_dir / rel
        if not path.is_file() or path.stat().st_size == 0:
            missing.append(rel)
        else:
            sizes.append(path.stat().st_size)
    if missing:
        rep.add(
            "CosyVoice 模型",
            FAIL,
            "模型文件缺失",
            "缺少: " + ", ".join(missing),
            "运行 python scripts/download_models.py（支持断点续传），完成后用 --check 校验。",
        )
        return False
    total_gb = sum(sizes) / (1024 ** 3)
    rep.add("CosyVoice 模型", OK, "模型文件齐全", f"{model_dir} ({total_gb:.2f} GB)")
    return True


def check_asr(rep: Report, settings: Settings) -> None:
    if not settings.asr_enabled:
        rep.add("ASR", WARN, "ASR 已禁用 (ASR_ENABLED=false)", "自定义音色需手动填写参考文本", "如需自动识别，设置 ASR_ENABLED=true。")
        return
    if not _pkg_version("faster_whisper"):
        rep.add("ASR", WARN, "未安装 faster-whisper", "创建自定义音色时将无法自动识别参考文本", "pip install faster-whisper")
        return
    rep.add(
        "ASR",
        OK,
        "faster-whisper 已安装",
        f"model={settings.asr_model}, device={settings.asr_device}, compute={settings.asr_compute_type}, HF_ENDPOINT={settings.hf_endpoint}",
    )
    cache = Path.home() / ".cache" / "huggingface" / "hub"
    if cache.is_dir() and any(cache.glob(f"*whisper*{settings.asr_model}*")):
        rep.add("ASR", OK, "ASR 模型已缓存")
    else:
        rep.add("ASR", WARN, "ASR 模型尚未下载", "首次识别时会从 HF_ENDPOINT 下载，需要网络", "保持网络可用，或预先用 huggingface-cli 下载。")


def collect(settings: Settings) -> Report:
    rep = Report()
    check_python(rep)
    check_ffmpeg(rep, settings)
    check_redis(rep, settings)
    has_torch, cuda_ok = check_torch(rep)
    rep.add(
        "配置",
        OK,
        "当前运行配置",
        f"TTS_PROVIDER={settings.tts_provider}, TASK_BACKEND={settings.task_backend}, DATA_DIR={settings.resolved_data_dir}",
    )
    if settings.tts_provider == "mock":
        rep.add("配置", WARN, "当前使用 Mock 合成", "仅用于界面/流程测试，不是真实语音", "设置 TTS_PROVIDER=cosyvoice3 并完成模型下载。")
    elif settings.tts_provider == "cosyvoice3":
        src_ok = check_cosyvoice_source(rep, settings)
        model_ok = check_model(rep, settings)
        if not has_torch:
            rep.add("CosyVoice", FAIL, "缺少 PyTorch", "", "安装 CUDA 版或 CPU 版 PyTorch。")
        elif src_ok and model_ok:
            rep.add("CosyVoice", OK, "就绪", "可运行 scripts/verify_cosyvoice.py 做一次真实推理验证")
        if not cuda_ok and has_torch:
            rep.add("CosyVoice", WARN, "将使用 CPU 推理", "速度较慢，约 2–5 倍实时", "建议配置 CUDA GPU 或保持耐心等待。")
    else:
        rep.add("配置", WARN, f"Provider '{settings.tts_provider}' 为预留实现", "GPT-SoVITS 仅预留接口", "切换到 cosyvoice3 或 mock。")
    check_asr(rep, settings)
    return rep


def main() -> int:
    parser = argparse.ArgumentParser(description="AI 声音模仿器 environment check")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    report = collect(settings)
    if args.json:
        print(json.dumps(report.items, ensure_ascii=False, indent=2))
    else:
        print("AI 声音模仿器 — 环境检查")
        report.render()
        fails = [i for i in report.items if i["status"] == FAIL]
        warns = [i for i in report.items if i["status"] == WARN]
        print(f"\n总计: {len(report.items)} 项检查, {len(fails)} 项失败, {len(warns)} 项警告")
    return 1 if any(i["status"] == FAIL for i in report.items) else 0


if __name__ == "__main__":
    raise SystemExit(main())
