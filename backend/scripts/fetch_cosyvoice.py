"""Fetch the CosyVoice inference package without requiring GitHub connectivity.

Primary route: jsDelivr GitHub CDN (file-by-file).
Fallback: git clone https://github.com/FunAudioLLM/CosyVoice.git <dest>

Usage: python scripts/fetch_cosyvoice.py [--dest ../../third_party/CosyVoice]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BRANCH = "main"
REPO = "FunAudioLLM/CosyVoice"
CDN = f"https://cdn.jsdelivr.net/gh/{REPO}@{BRANCH}"
CDN_MATCHA = "https://cdn.jsdelivr.net/gh/shivammehta25/Matcha-TTS@main"
# Some CosyVoice 3 inference files (flow/DiT, matcha.utils) are newer than the
# jsDelivr snapshot of the upstream tree. They are identical to the public
# CosyVoice 3 mirror below.
CDN_MIRROR = "https://cdn.jsdelivr.net/gh/leezhao415/MirrorVoice-CosyVoice3-App@main"
TREE_API = f"https://data.jsdelivr.com/v1/packages/gh/{REPO}@{BRANCH}?structure=flat"
PREFIXES = ("/cosyvoice/", "/asset/zero_shot_prompt.wav")


def _download(url: str, dest: Path, timeout: int = 60) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "ai-voice-imitator-setup"})
    with urllib.request.urlopen(req, timeout=timeout) as response, tmp.open("wb") as out:
        while True:
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)


def fetch_via_cdn(dest: Path) -> int:
    req = urllib.request.Request(TREE_API, headers={"User-Agent": "ai-voice-imitator-setup"})
    with urllib.request.urlopen(req, timeout=30) as response:
        tree = json.loads(response.read().decode("utf-8"))
    files = []
    for item in tree.get("files", []):
        name = item["name"]
        if name.endswith("/"):
            continue
        # Training / dataset / export scripts are not needed for inference.
        if name.startswith(("/cosyvoice/dataset/", "/cosyvoice/bin/")) or name in (
            "/cosyvoice/llm/llm_vllm.py",
            "/cosyvoice/llm/vllm_use_cosyvoice2_model.py",
            "/cosyvoice/llm/llm_dpo.py",
            "/cosyvoice/utils/executor_dpo.py",
            "/cosyvoice/utils/losses_dpo.py",
            "/cosyvoice/utils/train_utils_dpo.py",
            "/cosyvoice/flow/flow_matching_dpo.py",
        ):
            continue
        if name.startswith(PREFIXES) or name in ("/LICENSE", "/requirements.txt"):
            files.append(item)
    # Files added upstream after the CDN tree snapshot + Matcha-TTS submodule components.
    extras = {
        "cosyvoice/utils/onnx.py": f"{CDN}/cosyvoice/utils/onnx.py",
        "third_party/Matcha-TTS/matcha/__init__.py": f"{CDN_MATCHA}/matcha/__init__.py",
        "third_party/Matcha-TTS/matcha/hifigan/__init__.py": f"{CDN_MATCHA}/matcha/hifigan/__init__.py",
        "third_party/Matcha-TTS/matcha/hifigan/models.py": f"{CDN_MATCHA}/matcha/hifigan/models.py",
        "third_party/Matcha-TTS/matcha/hifigan/xutils.py": f"{CDN_MATCHA}/matcha/hifigan/xutils.py",
        "third_party/Matcha-TTS/matcha/hifigan/config.py": f"{CDN_MATCHA}/matcha/hifigan/config.py",
        "third_party/Matcha-TTS/matcha/hifigan/env.py": f"{CDN_MATCHA}/matcha/hifigan/env.py",
        "third_party/Matcha-TTS/matcha/hifigan/LICENSE": f"{CDN_MATCHA}/matcha/hifigan/LICENSE",
        "third_party/Matcha-TTS/matcha/models/__init__.py": f"{CDN_MATCHA}/matcha/models/__init__.py",
        "third_party/Matcha-TTS/matcha/models/components/__init__.py": f"{CDN_MATCHA}/matcha/models/components/__init__.py",
        "third_party/Matcha-TTS/matcha/models/components/decoder.py": f"{CDN_MATCHA}/matcha/models/components/decoder.py",
        "third_party/Matcha-TTS/matcha/models/components/flow_matching.py": f"{CDN_MATCHA}/matcha/models/components/flow_matching.py",
        "third_party/Matcha-TTS/matcha/models/components/transformer.py": f"{CDN_MATCHA}/matcha/models/components/transformer.py",
        "third_party/Matcha-TTS/matcha/models/components/text_encoder.py": f"{CDN_MATCHA}/matcha/models/components/text_encoder.py",
        "third_party/Matcha-TTS/matcha/models/components/__init__.py": f"{CDN_MATCHA}/matcha/models/components/__init__.py",
        # CosyVoice 3 additions not yet present in the jsDelivr upstream snapshot:
        "cosyvoice/flow/DiT/dit.py": f"{CDN_MIRROR}/cosyvoice/flow/DiT/dit.py",
        "cosyvoice/flow/DiT/modules.py": f"{CDN_MIRROR}/cosyvoice/flow/DiT/modules.py",
        "third_party/Matcha-TTS/matcha/utils/__init__.py": f"{CDN_MATCHA}/matcha/utils/__init__.py",
        "third_party/Matcha-TTS/matcha/utils/audio.py": f"{CDN_MATCHA}/matcha/utils/audio.py",
        "third_party/Matcha-TTS/matcha/utils/instantiators.py": f"{CDN_MATCHA}/matcha/utils/instantiators.py",
        "third_party/Matcha-TTS/matcha/utils/logging_utils.py": f"{CDN_MATCHA}/matcha/utils/logging_utils.py",
        "third_party/Matcha-TTS/matcha/utils/pylogger.py": f"{CDN_MATCHA}/matcha/utils/pylogger.py",
        "third_party/Matcha-TTS/matcha/utils/rich_utils.py": f"{CDN_MATCHA}/matcha/utils/rich_utils.py",
        "third_party/Matcha-TTS/matcha/utils/utils.py": f"{CDN_MATCHA}/matcha/utils/utils.py",
    }
    for rel, url in extras.items():
        files.append({"name": "/" + rel, "size": -1, "url": url})
    print(f"[fetch] {len(files)} files from jsDelivr")

    def work(item):
        name = item["name"]
        rel = name.lstrip("/")
        target = dest / rel
        if target.is_file() and target.stat().st_size > 0 and (
            item["size"] <= 0 or target.stat().st_size == item["size"]
        ):
            return rel, "cached"
        url = item.get("url") or f"{CDN}/{urllib.parse.quote(rel, safe='/._-')}"
        for attempt in range(3):
            try:
                _download(url, target)
                break
            except Exception as exc:  # noqa: BLE001
                if attempt == 2:
                    raise RuntimeError(f"{rel}: {exc}") from exc
                time.sleep(1.5 * (attempt + 1))
        return rel, "ok"

    count = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(work, item) for item in files]
        for fut in concurrent.futures.as_completed(futures):
            try:
                _rel, status = fut.result()
                count += 1
            except Exception as exc:  # noqa: BLE001
                print(f"[fetch] failed: {exc}", file=sys.stderr)
                raise
    return count


MATCHA_UTILS_SHIM = '''"""Compatibility shim.

The upstream Matcha-TTS package eagerly imports Lightning/training utilities in
this module. CosyVoice inference only needs ``matcha.utils.audio.mel_spectrogram``
(and ``matcha.models`` / ``matcha.hifigan`` components), so the heavy training
imports are omitted to keep the inference environment lightweight.
"""

__all__ = []
'''

FRONTEND_CUDA_EP_OLD = '''        self.speech_tokenizer_session = onnxruntime.InferenceSession(speech_tokenizer_model, sess_options=option,
                                                                     providers=["CUDAExecutionProvider" if torch.cuda.is_available() else
                                                                                "CPUExecutionProvider"])'''
FRONTEND_CUDA_EP_NEW = '''        # Compat: only select the CUDA EP when onnxruntime was built with it
        # (a CPU-only onnxruntime raises if an unavailable provider is requested).
        _ort_providers = onnxruntime.get_available_providers()
        _speech_tokenizer_providers = (
            ["CUDAExecutionProvider", "CPUExecutionProvider"]
            if torch.cuda.is_available() and "CUDAExecutionProvider" in _ort_providers
            else ["CPUExecutionProvider"]
        )
        self.speech_tokenizer_session = onnxruntime.InferenceSession(
            speech_tokenizer_model, sess_options=option, providers=_speech_tokenizer_providers)'''


PYLOGGER_SHIM = '''"""Compatibility shim (no Lightning dependency).

Upstream Matcha-TTS wraps logger methods with ``lightning.pytorch.utilities.rank_zero_only``.
Inference is single-process, so a plain logger is sufficient.
"""
import logging


def get_pylogger(name: str = __name__) -> logging.Logger:
    return logging.getLogger(name)
'''

PROCESSOR_IMPORT_OLD = '''import pyarrow.parquet as pq
from io import BytesIO
import numpy as np
import whisper
import torch
import torchaudio
from torch.nn.utils.rnn import pad_sequence
import torch.nn.functional as F
import pyworld as pw
from cosyvoice.utils.onnx import embedding_extractor, online_feature'''
PROCESSOR_IMPORT_NEW = '''# Compat: training-only dependencies are optional for inference. The yaml files
# reference these functions by name, so the module must stay importable without
# pyarrow / pyworld installed.
try:
    import pyarrow.parquet as pq
except Exception:  # noqa: BLE001
    pq = None
from io import BytesIO
import numpy as np
import whisper
import torch
import torchaudio
from torch.nn.utils.rnn import pad_sequence
import torch.nn.functional as F
try:
    import pyworld as pw
except Exception:  # noqa: BLE001
    pw = None
from cosyvoice.utils.onnx import embedding_extractor, online_feature'''


def apply_patches(dest: Path) -> list[str]:
    """Apply the minimal compatibility patches required for local inference.

    1. matcha.utils.__init__ / pylogger only import Lightning for training helpers.
    2. CosyVoice's frontend always requests the ONNX CUDA provider whenever
       torch.cuda is available, which crashes with a CPU-only onnxruntime.
    3. cosyvoice.dataset.processor (named in cosyvoice3.yaml) imports training-only
       pyarrow / pyworld; make them optional so the config can be loaded.
    """
    patched: list[str] = []
    init_file = dest / "third_party" / "Matcha-TTS" / "matcha" / "utils" / "__init__.py"
    if init_file.is_file() and "Compatibility shim" not in init_file.read_text(encoding="utf-8", errors="ignore"):
        init_file.write_text(MATCHA_UTILS_SHIM, encoding="utf-8")
        patched.append("matcha.utils shim")
    pylogger = dest / "third_party" / "Matcha-TTS" / "matcha" / "utils" / "pylogger.py"
    if pylogger.is_file() and "lightning" in pylogger.read_text(encoding="utf-8", errors="ignore"):
        pylogger.write_text(PYLOGGER_SHIM, encoding="utf-8")
        patched.append("matcha.pylogger shim")
    processor = dest / "cosyvoice" / "dataset" / "processor.py"
    if processor.is_file():
        text = processor.read_text(encoding="utf-8")
        if PROCESSOR_IMPORT_OLD in text:
            processor.write_text(text.replace(PROCESSOR_IMPORT_OLD, PROCESSOR_IMPORT_NEW), encoding="utf-8")
            patched.append("processor optional imports")
    frontend = dest / "cosyvoice" / "cli" / "frontend.py"
    if frontend.is_file():
        text = frontend.read_text(encoding="utf-8")
        if FRONTEND_CUDA_EP_OLD in text:
            frontend.write_text(text.replace(FRONTEND_CUDA_EP_OLD, FRONTEND_CUDA_EP_NEW), encoding="utf-8")
            patched.append("onnxruntime provider compat")
    return patched


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", default=str(Path(__file__).resolve().parents[2] / "third_party" / "CosyVoice"))
    args = parser.parse_args()
    dest = Path(args.dest).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    try:
        count = fetch_via_cdn(dest)
        print(f"[fetch] done: {count} files -> {dest}")
        for item in apply_patches(dest):
            print(f"[fetch] patched: {item}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[fetch] CDN route failed ({exc}); trying git clone...", file=sys.stderr)
        # jsDelivr's tree metadata may report slightly older sizes; trust presence of content.
        source = dest / "asset" / "zero_shot_prompt.wav"
        target = dest / "cosyvoice" / "cli" / "cosyvoice.py"
        if source.is_file() and target.is_file():
            for item in apply_patches(dest):
                print(f"[fetch] patched: {item}")
            return 0
        code = subprocess.call(["git", "clone", "--depth", "1", f"https://github.com/{REPO}.git", str(dest)])
        if code == 0:
            for item in apply_patches(dest):
                print(f"[fetch] patched: {item}")
        return code


if __name__ == "__main__":
    raise SystemExit(main())
