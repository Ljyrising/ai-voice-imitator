"""Real CosyVoice 3 verification: load model, synthesize speech, measure RTF.

Stage-0 / acceptance helper. It exercises the exact production provider code
(``app.services.tts.cosyvoice3.CosyVoice3Provider``) with a reference clip +
text, then writes WAV outputs and a JSON report containing:
  - model load time
  - synthesis time, audio duration and RTF per run
  - GPU memory (torch allocator + nvidia-smi) and process RSS

Usage:
    python scripts/verify_cosyvoice.py
    python scripts/verify_cosyvoice.py --repeat 20          # 20-segment stability
    python scripts/verify_cosyvoice.py --text "自定义测试文本" --no-fp16
    python scripts/verify_cosyvoice.py --ref-wav voice.wav --ref-text "参考音频对应的文字"
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_REPO = PROJECT_ROOT / "third_party" / "CosyVoice"
DEFAULT_MODEL_DIR = BACKEND_DIR / "data" / "models" / "Fun-CosyVoice3-0.5B-2512"
DEFAULT_REF_TEXT = "希望你以后能够做的比我还好呦。"
DEFAULT_TEXT = (
    "傍晚的风从街角吹过来，把一整天的忙碌都轻轻带走了。"
    "小城里的人们陆续回到家中，厨房亮起暖黄的灯光，远处传来孩子们的笑声。"
    "我们总以为时间过得很快，其实真正留下来的，是那些被认真对待的普通日子。"
    "接下来，请和我一起，把这段故事慢慢地讲完。"
)


def process_rss_mb() -> float | None:
    try:
        import psutil  # type: ignore

        return psutil.Process(os.getpid()).memory_info().rss / (1024 ** 2)
    except Exception:  # noqa: BLE001
        pass
    try:
        if os.name == "nt":
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return counters.WorkingSetSize / (1024 ** 2)
        else:
            import resource  # type: ignore

            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except Exception:  # noqa: BLE001
        return None
    return None


def gpu_memory() -> dict:
    info: dict = {}
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            info["torch_allocated_mb"] = round(torch.cuda.memory_allocated() / (1024 ** 2), 1)
            info["torch_reserved_mb"] = round(torch.cuda.memory_reserved() / (1024 ** 2), 1)
            info["torch_max_allocated_mb"] = round(torch.cuda.max_memory_allocated() / (1024 ** 2), 1)
            info["torch_max_reserved_mb"] = round(torch.cuda.max_memory_reserved() / (1024 ** 2), 1)
            info["device"] = torch.cuda.get_device_name(0)
            props = torch.cuda.get_device_properties(0)
            info["total_vram_mb"] = round(props.total_memory / (1024 ** 2), 1)
    except Exception as exc:  # noqa: BLE001
        info["error"] = str(exc)
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run(
                [smi, "--query-gpu=memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if out.returncode == 0 and out.stdout.strip():
                used, total, util = [p.strip() for p in out.stdout.strip().splitlines()[0].split(",")]
                info["nvidia_smi_used_mb"] = float(used)
                info["nvidia_smi_total_mb"] = float(total)
                info["nvidia_smi_util_pct"] = float(util)
        except Exception:  # noqa: BLE001
            pass
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify real CosyVoice 3 inference and measure RTF")
    parser.add_argument("--repo", default=str(DEFAULT_REPO))
    parser.add_argument("--model-dir", default=str(DEFAULT_MODEL_DIR))
    parser.add_argument("--ref-wav", default="", help="reference clip (default: <repo>/asset/zero_shot_prompt.wav)")
    parser.add_argument("--ref-text", default=DEFAULT_REF_TEXT)
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument("--out-dir", default=str(BACKEND_DIR / "data" / "tmp" / "verify_cosyvoice"))
    parser.add_argument("--fp16", dest="fp16", action="store_true", default=True)
    parser.add_argument("--no-fp16", dest="fp16", action="store_false")
    parser.add_argument("--repeat", type=int, default=1, help="run synthesis N times for stability stats")
    parser.add_argument("--no-warmup", dest="warmup", action="store_false", default=True)
    parser.add_argument("--save-report", default="")
    args = parser.parse_args()

    from app.config import Settings
    from app.services.tts.base import TTSRequest
    from app.services.tts.cosyvoice import CosyVoice3Provider

    repo = Path(args.repo).expanduser().resolve()
    model_dir = Path(args.model_dir).expanduser().resolve()
    ref_wav = Path(args.ref_wav).expanduser().resolve() if args.ref_wav else repo / "asset" / "zero_shot_prompt.wav"
    if not ref_wav.is_file():
        print(f"[verify] reference clip not found: {ref_wav}", file=sys.stderr)
        return 2
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    settings = Settings(
        tts_provider="cosyvoice3",
        cosyvoice_repo_dir=repo,
        cosyvoice_model_dir=model_dir,
        cosyvoice_fp16=args.fp16,
    )
    provider = CosyVoice3Provider(settings)
    health = provider.health()
    print(f"[verify] provider ready={health.ready} device={health.device} model={health.model}")
    if not health.ready:
        print(f"[verify] NOT READY: {health.message}", file=sys.stderr)
        for warning in health.warnings:
            print(f"  - {warning}", file=sys.stderr)
        return 1

    report: dict = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "provider": provider.name,
        "model": provider.model_id,
        "repo": str(repo),
        "model_dir": str(model_dir),
        "fp16": args.fp16,
        "reference_wav": str(ref_wav),
        "reference_text": args.ref_text,
        "text": args.text,
        "text_characters": len(args.text),
        "runs": [],
    }
    report["rss_before_mb"] = process_rss_mb()
    report["gpu_before"] = gpu_memory()

    def synth(label: str, text: str, index: int) -> dict | None:
        output = out_dir / f"{label}.wav"
        request = TTSRequest(
            text=text,
            voice_id="verify",
            voice_name="verify",
            voice_type="custom",
            reference_audio_path=ref_wav,
            reference_text=args.ref_text,
        )
        started = time.perf_counter()
        try:
            result = provider.synthesize(request, output)
        except Exception as exc:  # noqa: BLE001
            elapsed = time.perf_counter() - started
            print(f"[verify] run {index} FAILED after {elapsed:.2f}s: {type(exc).__name__}: {exc}", file=sys.stderr)
            return {"index": index, "ok": False, "error": f"{type(exc).__name__}: {exc}", "wall_seconds": round(elapsed, 3)}
        wall = time.perf_counter() - started
        run = {
            "index": index,
            "ok": True,
            "output": str(output),
            "audio_seconds": result.duration,
            "sample_rate": result.sample_rate,
            "load_seconds": result.load_seconds,
            "synth_seconds": result.synth_seconds,
            "wall_seconds": round(wall, 3),
            "rtf": result.rtf,
            "device": result.device,
            "rss_mb": round(process_rss_mb() or 0.0, 1),
            "gpu": gpu_memory(),
        }
        status = "OK" if result.rtf <= 1.0 else "SLOW"
        print(
            f"[verify] run {index} {status}: audio={result.duration:.2f}s synth={result.synth_seconds:.2f}s "
            f"RTF={result.rtf:.3f} device={result.device} -> {output.name}"
        )
        return run

    # Warm-up (CUDA kernels / lazy imports / frontend tokenizer caches).
    if args.warmup:
        print("[verify] warm-up synthesis ...")
        warm = synth("warmup", "你好，这是一次简短的预热测试。", 0)
        report["warmup"] = warm
        if warm and warm.get("ok"):
            report["load_seconds"] = warm.get("load_seconds")

    failures = 0
    for i in range(1, max(1, args.repeat) + 1):
        label = "output" if args.repeat == 1 else f"segment_{i:02d}"
        run = synth(label, args.text, i)
        assert run is not None
        report["runs"].append(run)
        if not run["ok"]:
            failures += 1

    ok_runs = [r for r in report["runs"] if r.get("ok")]
    if ok_runs:
        rtfs = [r["rtf"] for r in ok_runs]
        report["summary"] = {
            "runs": len(report["runs"]),
            "succeeded": len(ok_runs),
            "failed": failures,
            "audio_seconds_mean": round(statistics.mean(r["audio_seconds"] for r in ok_runs), 2),
            "synth_seconds_mean": round(statistics.mean(r["synth_seconds"] for r in ok_runs), 2),
            "rtf_mean": round(statistics.mean(rtfs), 3),
            "rtf_median": round(statistics.median(rtfs), 3),
            "rtf_max": round(max(rtfs), 3),
            "rtf_min": round(min(rtfs), 3),
            "rtf_target_met": max(rtfs) <= 1.0,
            "gpu_peak_allocated_mb": max((r.get("gpu", {}).get("torch_max_allocated_mb", 0) for r in ok_runs), default=0),
            "gpu_peak_reserved_mb": max((r.get("gpu", {}).get("torch_max_reserved_mb", 0) for r in ok_runs), default=0),
            "rss_peak_mb": max((r.get("rss_mb", 0) for r in ok_runs), default=0),
        }
        summary = report["summary"]
        print("\n[verify] summary")
        print(f"  runs={summary['runs']} ok={summary['succeeded']} failed={summary['failed']}")
        print(
            f"  audio mean={summary['audio_seconds_mean']}s synth mean={summary['synth_seconds_mean']}s "
            f"RTF mean={summary['rtf_mean']} median={summary['rtf_median']} max={summary['rtf_max']}"
        )
        print(f"  RTF<=1.0 target met: {summary['rtf_target_met']}")
        print(
            f"  GPU peak allocated={summary['gpu_peak_allocated_mb']}MB reserved={summary['gpu_peak_reserved_mb']}MB "
            f"| process RSS peak={summary['rss_peak_mb']}MB"
        )
    report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    report["gpu_after"] = gpu_memory()

    report_path = Path(args.save_report).expanduser() if args.save_report else out_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[verify] report written to {report_path}")
    if failures or not ok_runs:
        return 1
    return 0 if report.get("summary", {}).get("rtf_target_met") else 0


if __name__ == "__main__":
    raise SystemExit(main())
