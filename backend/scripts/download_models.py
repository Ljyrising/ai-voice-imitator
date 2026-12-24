"""Download Fun-CosyVoice3-0.5B weights from ModelScope (resumable, size-verified).

ModelScope serves every file through a plain HTTPS endpoint:
    https://www.modelscope.cn/models/<repo>/resolve/<revision>/<path>
so no SDK / login is required. Only the inference-critical files are fetched by
default; training-only artifacts (fp32 ONNX estimator, RL checkpoint, batch
tokenizer) are skipped unless ``--include-optional`` is given.

Usage:
    python scripts/download_models.py                 # required files only
    python scripts/download_models.py --check         # verify what is on disk
    python scripts/download_models.py --include-optional
    python scripts/download_models.py --dest ./models/Fun-CosyVoice3-0.5B-2512
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

DEFAULT_REPO = "FunAudioLLM/Fun-CosyVoice3-0.5B-2512"
DEFAULT_REVISION = "master"
DEFAULT_DEST = Path(__file__).resolve().parents[1] / "data" / "models" / "Fun-CosyVoice3-0.5B-2512"

REQUIRED_FILES = [
    "cosyvoice3.yaml",
    "campplus.onnx",
    "speech_tokenizer_v3.onnx",
    "llm.pt",
    "flow.pt",
    "hift.pt",
    "CosyVoice-BlankEN/config.json",
    "CosyVoice-BlankEN/generation_config.json",
    "CosyVoice-BlankEN/merges.txt",
    "CosyVoice-BlankEN/model.safetensors",
    "CosyVoice-BlankEN/tokenizer_config.json",
    "CosyVoice-BlankEN/vocab.json",
]
OPTIONAL_FILES = [
    "README.md",
    "asset/dingding.png",
    "flow.decoder.estimator.fp32.onnx",
    "llm.rl.pt",
    "speech_tokenizer_v3.batch.onnx",
]

CHUNK = 1024 * 1024
TIMEOUT = (20, 120)


def _api(repo: str, revision: str) -> str:
    return f"https://www.modelscope.cn/api/v1/models/{repo}/repo/files?Revision={revision}&Recursive=true"


def _resolve(repo: str, revision: str, path: str) -> str:
    return f"https://www.modelscope.cn/models/{repo}/resolve/{revision}/{path}"


def _human(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024 or unit == "TB":
            return f"{num:.1f}{unit}" if unit != "B" else f"{int(num)}B"
        num /= 1024
    return f"{num:.1f}TB"


def fetch_remote_sizes(session: requests.Session, repo: str, revision: str) -> dict[str, int]:
    response = session.get(_api(repo, revision), timeout=TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    if payload.get("Code") != 200:
        raise RuntimeError(f"ModelScope API error: {payload.get('Message') or payload}")
    sizes: dict[str, int] = {}
    for item in payload["Data"]["Files"]:
        if item.get("Type") == "blob":
            sizes[item["Path"]] = int(item["Size"])
    return sizes


def download_file(
    session: requests.Session,
    repo: str,
    revision: str,
    path: str,
    dest: Path,
    expected_size: int | None,
    label: str = "",
) -> bool:
    """Download one file with HTTP Range resume. Returns True when downloaded."""
    target = dest / path
    target.parent.mkdir(parents=True, exist_ok=True)
    if expected_size and target.is_file() and target.stat().st_size == expected_size:
        print(f"[skip] {path} ({_human(expected_size)}) already complete")
        return False
    part = target.with_name(target.name + ".part")
    existing = part.stat().st_size if part.is_file() else 0
    if expected_size and existing > expected_size:
        part.unlink()
        existing = 0
    url = _resolve(repo, revision, path)
    for attempt in range(1, 5):
        try:
            headers = {"Range": f"bytes={existing}-"} if existing else {}
            with session.get(url, headers=headers, stream=True, timeout=TIMEOUT) as response:
                if response.status_code == 416:  # already fully downloaded
                    response.close()
                    break
                if existing and response.status_code == 200:
                    # Server ignored Range: restart cleanly.
                    existing = 0
                response.raise_for_status()
                total = expected_size or (
                    existing + int(response.headers["Content-Length"])
                    if response.headers.get("Content-Length")
                    else 0
                )
                mode = "ab" if existing else "wb"
                downloaded = existing
                started = time.perf_counter()
                last_print = 0.0
                with part.open(mode) as handle:
                    for chunk in response.iter_content(CHUNK):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        downloaded += len(chunk)
                        now = time.perf_counter()
                        if now - last_print >= 2.0 or downloaded == total:
                            last_print = now
                            speed = (downloaded - existing) / max(now - started, 1e-6)
                            pct = f"{downloaded / total * 100:5.1f}%" if total else "  ?  "
                            print(
                                f"\r[get ] {label or path} {pct} "
                                f"{_human(downloaded)}/{_human(total) if total else '?'} "
                                f"({_human(speed)}/s)   ",
                                end="",
                                flush=True,
                            )
                print()
            if expected_size and part.stat().st_size != expected_size:
                raise RuntimeError(
                    f"size mismatch: got {part.stat().st_size}, expected {expected_size}"
                )
            part.replace(target)
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"\n[warn] {path} attempt {attempt} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            if part.is_file():
                existing = part.stat().st_size
            if attempt == 4:
                raise
            time.sleep(2.0 * attempt)
    if part.is_file():
        part.replace(target)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Download CosyVoice 3 model weights from ModelScope")
    parser.add_argument("--dest", default=str(DEFAULT_DEST), help="target model directory")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--revision", default=DEFAULT_REVISION)
    parser.add_argument("--include-optional", action="store_true", help="also download training-only artifacts")
    parser.add_argument("--check", action="store_true", help="only verify local files")
    args = parser.parse_args()

    dest = Path(args.dest).expanduser().resolve()
    files = REQUIRED_FILES + (OPTIONAL_FILES if args.include_optional else [])
    session = requests.Session()
    session.headers.update({"User-Agent": "ai-voice-imitator-setup/1.0"})

    sizes: dict[str, int] = {}
    try:
        sizes = fetch_remote_sizes(session, args.repo, args.revision)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] cannot reach ModelScope file list ({exc}); will rely on local size only", file=sys.stderr)

    if args.check:
        missing = []
        for rel in files:
            target = dest / rel
            expect = sizes.get(rel)
            ok = target.is_file() and (not expect or target.stat().st_size == expect)
            print(f"[{'ok' if ok else 'missing'}] {rel} ({_human(target.stat().st_size) if target.is_file() else '-'})")
            if not ok:
                missing.append(rel)
        if missing:
            print(f"\n{len(missing)} file(s) missing/incomplete. Run download_models.py to fetch them.")
            return 1
        local_total = sum((dest / rel).stat().st_size for rel in files if (dest / rel).is_file())
        print(f"\nAll {len(files)} files present in {dest} ({_human(local_total)}).")
        return 0

    dest.mkdir(parents=True, exist_ok=True)
    total_expected = sum(sizes.get(rel, 0) for rel in files)
    print(f"[model] repo={args.repo} revision={args.revision}")
    print(f"[model] dest={dest}")
    if total_expected:
        print(f"[model] {len(files)} files, ~{_human(total_expected)} total")
    started = time.perf_counter()
    for index, rel in enumerate(files, 1):
        label = f"({index}/{len(files)}) {rel}"
        download_file(session, args.repo, args.revision, rel, dest, sizes.get(rel), label=label)
    elapsed = time.perf_counter() - started
    total_local = sum((dest / rel).stat().st_size for rel in files if (dest / rel).is_file())
    print(f"[model] done in {elapsed:.1f}s, {_human(total_local)} on disk")
    print(f"[model] next: python scripts/verify_cosyvoice.py --model-dir \"{dest}\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
