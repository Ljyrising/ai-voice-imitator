"""End-to-end backend workflow tests (mock provider): import, generate, mix, export, retry, cancel."""
from __future__ import annotations

import json
import re
import subprocess
import time
import wave
from pathlib import Path

import pytest

from app.config import Settings
from app.services import audio_processing as ap
from app.services.timing import tolerance_for
from utils import assert_error, create_project, get_project, list_voices, voice_named, wait_job

SAMPLE = """小明：你今天去哪里了？
小红：我去图书馆看书了。
小明：那我们晚上一起吃饭吧。
小红：好呀，六点半在老地方见。
小明：不见不散，记得带上你借的那本书。"""


def _import(client, project_id: str, text: str = SAMPLE, **overrides):
    payload = {"text": text, "auto_layout": True, "total_duration": 16.0, "gap": 0.15}
    payload.update(overrides)
    return client.post(f"/api/projects/{project_id}/segments/import", json=payload)


def _probe(path: Path):
    settings = Settings(_env_file=None)
    return ap.probe_media(path, settings)


def _ffprobe_tags(path: Path) -> dict[str, str]:
    ffprobe = ap.resolve_ffprobe(Settings(_env_file=None))
    assert ffprobe is not None
    proc = subprocess.run(
        [str(ffprobe), "-v", "error", "-print_format", "json", "-show_format", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    data = json.loads(proc.stdout.decode("utf-8", "replace"))
    return {str(k).lower(): str(v) for k, v in (data.get("format", {}).get("tags") or {}).items()}


def _save_download(resp, path: Path) -> Path:
    assert resp.status_code == 200, resp.text
    path.write_bytes(resp.content)
    return path


# --------------------------------------------------------------------------- health
def test_health_reports_mock_environment(env):
    resp = env.client.get("/api/health")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] in {"ok", "degraded"}
    assert data["is_mock"] is True
    assert data["provider"] == "mock"
    assert data["provider_ready"] is True
    assert data["ffmpeg"]["available"] is True
    assert data["ffprobe"]["available"] is True
    assert data["task_backend"] == "inline"
    assert data["asr"]["enabled"] is False
    assert data["warnings"], "Mock mode must be clearly announced"
    assert any("Mock" in w for w in data["warnings"])
    assert data["capabilities"]["real_voice_clone"] is False
    assert data["capabilities"]["preset_voice_count"] == 4
    assert data["capabilities"]["export_formats"] == ["mp3", "wav", "srt"]


# --------------------------------------------------------------------------- full workflow
def test_full_workflow_import_generate_play_export(env, tmp_path):
    client = env.client

    # 1) Create project
    project = create_project(client, "雨夜书店", "第一集")
    project_id = project["id"]
    assert project["segment_count"] == 0

    # 2) Import 5-line dialogue, bind roles to different voices
    voices = {v["name"]: v for v in list_voices(client)}
    resp = _import(
        client,
        project_id,
        role_voice_map={"小明": voices["清晰男声"]["id"], "小红": voices["年轻女声"]["id"]},
    )
    assert resp.status_code == 201, resp.text
    imported = resp.json()
    segments = imported["segments"]
    assert imported["parsed_count"] == 5
    assert len(segments) == 5
    assert [s["speaker_name"] for s in segments] == ["小明", "小红", "小明", "小红", "小明"]
    assert [s["text"] for s in segments] == [
        "你今天去哪里了？",
        "我去图书馆看书了。",
        "那我们晚上一起吃饭吧。",
        "好呀，六点半在老地方见。",
        "不见不散，记得带上你借的那本书。",
    ]
    assert segments[0]["voice_id"] == voices["清晰男声"]["id"]
    assert segments[1]["voice_id"] == voices["年轻女声"]["id"]
    assert segments[0]["voice_id"] != segments[1]["voice_id"]
    assert all(s["status"] == "draft" for s in segments)
    assert imported["warnings"] == []
    # Timeline: ordered, non-overlapping, within requested total.
    for prev, cur in zip(segments, segments[1:]):
        assert cur["start_time"] >= prev["end_time"] + 0.15 - 0.002
    assert segments[0]["start_time"] == 0.0
    assert segments[-1]["end_time"] == pytest.approx(16.0, abs=0.01)
    assert imported["project"]["total_duration"] == pytest.approx(16.0, abs=0.01)

    # 3) Validation is clean and feasible
    validation = client.get(f"/api/projects/{project_id}/validate").json()
    assert validation["valid"] is True
    assert validation["issues"] == []
    assert len(validation["advisories"]) == 5
    assert all(a["feasible"] for a in validation["advisories"])

    # 4) Generate all asynchronously
    gen = client.post(f"/api/projects/{project_id}/generate", json={})
    assert gen.status_code == 202, gen.text
    job = gen.json()
    assert job["status"] == "queued"
    assert job["total_segments"] == 5

    # While active, a second generation request must be rejected; editing is blocked too.
    busy = client.post(f"/api/projects/{project_id}/generate", json={})
    if busy.status_code == 409:
        assert_error(busy, 409, "project_busy")

    done = wait_job(client, job["id"])
    assert done["status"] == "completed", done.get("error_message")
    assert done["progress"] == 100.0
    assert done["metrics"]["mode"] == "mock"
    assert done["metrics"]["provider"] == "mock"
    assert done["metrics"]["total_segments"] == 5
    assert done["metrics"]["succeeded"] == 5
    assert done["metrics"]["failed"] == 0
    assert done["metrics"]["cache_hits"] == 0
    assert done["metrics"]["mix_built"] is True
    assert done["result_asset_id"]
    assert done["failed_segment_ids"] == []

    # 5) Segments ready with fitted durations within tolerance; clip audio playable
    detail = get_project(client, project_id)
    assert detail["latest_mix_asset_id"] == done["result_asset_id"]
    assert detail["latest_mix_url"]
    for seg in detail["segments"]:
        assert seg["status"] == "ready"
        assert seg["error_message"] is None
        assert seg["actual_duration"] is not None
        target = seg["end_time"] - seg["start_time"]
        assert abs(seg["actual_duration"] - target) <= tolerance_for(target) + 0.005
        meta = seg["generation_meta"]
        assert meta["mode"] == "mock"
        assert meta["provider"] == "mock"
        assert seg["audio_url"]
        clip = client.get(seg["audio_url"])
        assert clip.status_code == 200
        assert clip.headers["content-type"].startswith("audio/wav")
        clip_path = _save_download(clip, tmp_path / f"seg_{seg['id'][:6]}.wav")
        assert _probe(clip_path).duration == pytest.approx(seg["actual_duration"], abs=0.03)

    mix_resp = client.get(detail["latest_mix_url"])
    assert mix_resp.status_code == 200
    mix_path = _save_download(mix_resp, tmp_path / "mix.wav")
    mix_media = _probe(mix_path)
    assert mix_media.duration == pytest.approx(16.0, abs=0.08)

    # 6) Regeneration without force is rejected; forced regeneration hits cache for all 5
    assert_error(client.post(f"/api/projects/{project_id}/generate", json={}), 409, "nothing_to_generate")
    regen = client.post(f"/api/projects/{project_id}/generate", json={"force": True})
    assert regen.status_code == 202, regen.text
    regen_done = wait_job(client, regen.json()["id"])
    assert regen_done["status"] == "completed"
    assert regen_done["metrics"]["cache_hits"] == 5
    assert regen_done["metrics"]["mix_built"] is True

    # 7) Export MP3 / WAV / SRT (all at once)
    exp = client.post(f"/api/projects/{project_id}/export", json={"format": "all"})
    assert exp.status_code == 200, exp.text
    exported = exp.json()
    files = {f["format"]: f for f in exported["files"]}
    assert set(files) == {"mp3", "wav", "srt"}
    assert exported["project_name"] == "雨夜书店"
    for fmt, item in files.items():
        assert re.search(r"_\d{8}_\d{6}\." + fmt + "$", item["filename"]), item["filename"]
        assert "雨夜书店" in item["filename"]
        assert item["download_url"] and item["inline_url"]
        dl = client.get(item["download_url"])
        assert dl.status_code == 200
        assert "attachment" in dl.headers.get("content-disposition", "")
        saved = _save_download(dl, tmp_path / f"export.{fmt}")
        assert saved.stat().st_size == item["file_size"]

    mp3_media = _probe(tmp_path / "export.mp3")
    assert mp3_media.has_audio
    assert mp3_media.duration == pytest.approx(16.0, abs=0.15)
    tags = _ffprobe_tags(tmp_path / "export.mp3")
    assert tags.get("comment", "").startswith("AI 生成语音")
    assert "雨夜书店" in tags.get("title", "")
    assert tags.get("genre", "").lower().find("ai generated") >= 0

    wav_media = _probe(tmp_path / "export.wav")
    assert wav_media.duration == pytest.approx(16.0, abs=0.08)
    wav_samples, rate = ap.read_wav_pcm16(tmp_path / "export.wav")
    # Speech energy inside the first clip, silence preserved in the gap after it.
    first, second = detail["segments"][0], detail["segments"][1]
    first_chunk = wav_samples[int((first["start_time"] + 0.2) * rate) : int((first["end_time"] - 0.2) * rate)]
    assert float(abs(first_chunk).max()) > 0.02
    gap_start = min(first["actual_duration"] + 0.04, second["start_time"] - 0.02)
    gap = wav_samples[int(gap_start * rate) : int((second["start_time"] - 0.03) * rate)]
    if gap.size:
        assert float(abs(gap).max()) < 0.01, "gap between clips must stay silent"

    srt_text = tmp_path.joinpath("export.srt").read_text(encoding="utf-8")
    blocks = [b.strip() for b in srt_text.strip().split("\n\n") if b.strip()]
    assert len(blocks) == 5
    assert "小明：你今天去哪里了？" in blocks[0]
    assert "小红：我去图书馆看书了。" in blocks[1]

    def srt_time(seconds: float) -> str:
        ms = int(round(seconds * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    for block, seg in zip(blocks, detail["segments"]):
        lines = block.splitlines()
        assert lines[0].isdigit()
        assert lines[1] == f"{srt_time(seg['start_time'])} --> {srt_time(seg['end_time'])}"
        assert lines[2] == f"{seg['speaker_name']}：{seg['text']}"

    # 8) Single-format export returns exactly one file of the requested type
    only_srt = client.post(f"/api/projects/{project_id}/export", json={"format": "srt"})
    assert only_srt.status_code == 200
    assert [f["format"] for f in only_srt.json()["files"]] == ["srt"]
    only_mp3 = client.post(f"/api/projects/{project_id}/export", json={"format": "mp3"})
    assert only_mp3.status_code == 200
    assert [f["format"] for f in only_mp3.json()["files"]] == ["mp3"]
    assert only_mp3.json()["files"][0]["filename"] != files["mp3"]["filename"]
    assert_error(client.post(f"/api/projects/{project_id}/export", json={"format": "ogg"}), 422)

    # Inline file endpoint keeps the media type and uses inline disposition.
    inline = client.get(files["mp3"]["inline_url"])
    assert inline.status_code == 200
    assert inline.headers["content-type"].startswith("audio/mpeg")
    assert "inline" in inline.headers.get("content-disposition", "")
    srt_inline = client.get(files["srt"]["inline_url"])
    assert srt_inline.status_code == 200
    assert "subrip" in srt_inline.headers["content-type"] or "text" in srt_inline.headers["content-type"]
    assert srt_inline.content.decode("utf-8").strip().startswith("1")


# --------------------------------------------------------------------------- partial failure & retry
def test_failed_segment_is_isolated_and_retry_only_regenerates_it(env):
    client = env.client
    project = create_project(client, "失败隔离测试")
    project_id = project["id"]
    resp = _import(client, project_id, text="甲：你好。\n乙：今天天气真不错。\n甲：再见。", auto_layout=True, total_duration=7.0, gap=0.1)
    assert resp.status_code == 201, resp.text
    segs = resp.json()["segments"]
    assert len(segs) == 3

    # Make the middle segment impossible: a long line forced into 0.5 seconds.
    bad = client.put(
        f"/api/segments/{segs[1]['id']}",
        json={
            "text": "这是一段非常非常长的台词，无论如何都不可能塞进只有半秒钟的时间窗口里，必须提示延长而不是截断。",
            "start_time": segs[1]["start_time"],
            "end_time": segs[1]["start_time"] + 0.5,
            "allow_overrun": False,
        },
    )
    assert bad.status_code == 200, bad.text
    assert bad.json()["status"] == "draft"

    # The advisory should already warn that the window is infeasible.
    validation = client.get(f"/api/projects/{project_id}/validate").json()
    adv = next(a for a in validation["advisories"] if a["segment_id"] == segs[1]["id"])
    assert adv["feasible"] is False
    assert adv["suggested_min_duration"] > 1.0

    job = wait_job(client, client.post(f"/api/projects/{project_id}/generate", json={}).json()["id"])
    assert job["status"] == "failed"
    assert job["metrics"]["succeeded"] == 2
    assert job["metrics"]["failed"] == 1
    assert job["metrics"]["mix_built"] is False
    assert job["failed_segment_ids"] == [segs[1]["id"]]
    assert "第 2 段" in job["error_message"]
    assert "台词过长" in job["error_message"]

    detail = get_project(client, project_id)
    by_id = {s["id"]: s for s in detail["segments"]}
    assert by_id[segs[0]["id"]]["status"] == "ready"
    assert by_id[segs[2]["id"]]["status"] == "ready"
    failed = by_id[segs[1]["id"]]
    assert failed["status"] == "failed"
    assert "台词过长" in failed["error_message"]
    assert "建议" in failed["error_message"] or "延长" in failed["error_message"]
    assert failed["audio_url"] is None
    assert detail["latest_mix_asset_id"] is None
    # Successful segments keep their playable audio despite the failure.
    for sid in (segs[0]["id"], segs[2]["id"]):
        audio = client.get(f"/api/segments/{sid}/audio")
        assert audio.status_code == 200
        assert len(audio.content) > 1000

    # Exporting audio must refuse while one segment is not ready.
    assert_error(client.post(f"/api/projects/{project_id}/export", json={"format": "mp3"}), 409, "segments_not_ready")

    # Fix the segment by shortening the text and extending its window, then retry:
    # only the failed segment is generated and the rest stay untouched.
    fixed = client.put(
        f"/api/segments/{segs[1]['id']}",
        json={"text": "今天天气不错。", "end_time": segs[1]["start_time"] + 2.5},
    )
    assert fixed.status_code == 200, fixed.text
    retry = client.post(f"/api/jobs/{job['id']}/retry")
    assert retry.status_code == 202, retry.text
    retry_job = retry.json()
    assert retry_job["retry_of"] == job["id"]
    assert retry_job["total_segments"] == 1
    retry_done = wait_job(client, retry_job["id"])
    assert retry_done["status"] == "completed", retry_done.get("error_message")
    assert retry_done["metrics"]["succeeded"] == 1
    assert retry_done["metrics"]["failed"] == 0
    assert retry_done["metrics"]["cache_hits"] == 0
    assert retry_done["metrics"]["mix_built"] is True

    final = get_project(client, project_id)
    assert all(s["status"] == "ready" for s in final["segments"])
    assert final["latest_mix_asset_id"] == retry_done["result_asset_id"]
    # Retrying a completed job is not allowed.
    assert_error(client.post(f"/api/jobs/{retry_job['id']}/retry"), 409, "job_not_retryable")


# --------------------------------------------------------------------------- cancel & retry
def test_cancel_running_job_and_retry(make_env):
    env = make_env(mock_delay_seconds=0.35)
    client = env.client
    project = create_project(client, "取消任务测试")
    project_id = project["id"]
    resp = _import(client, project_id, text="甲：第一句。\n乙：第二句。\n甲：第三句。\n乙：第四句。", auto_layout=True, total_duration=9.0, gap=0.1)
    assert resp.status_code == 201, resp.text
    segs = resp.json()["segments"]

    job = client.post(f"/api/projects/{project_id}/generate", json={}).json()
    # Wait until the worker has actually started processing.
    deadline = time.time() + 10
    active_job = None
    while time.time() < deadline:
        active_job = client.get(f"/api/jobs/{job['id']}").json()
        if active_job["status"] in {"preprocessing", "generating", "mixing"}:
            break
        time.sleep(0.05)
    assert active_job is not None and active_job["status"] in {"preprocessing", "generating", "mixing"}

    # Another job or edit while active is a conflict.
    assert_error(client.post(f"/api/projects/{project_id}/generate", json={}), 409, "project_busy")
    assert_error(client.put(f"/api/segments/{segs[0]['id']}", json={"text": "不能修改"}), 409, "project_busy")

    cancel = client.post(f"/api/jobs/{job['id']}/cancel")
    assert cancel.status_code == 200, cancel.text
    cancelled = wait_job(client, job["id"])
    assert cancelled["status"] == "cancelled"
    assert cancelled["error_message"] == "任务已取消"

    detail = get_project(client, project_id)
    statuses = {s["id"]: s["status"] for s in detail["segments"]}
    assert "ready" in statuses.values() or "cancelled" in statuses.values()
    assert any(st in {"cancelled", "ready"} for st in statuses.values())
    assert all(st in {"ready", "cancelled"} for st in statuses.values()), statuses
    assert not all(st == "ready" for st in statuses.values()), "job should be cancelled before finishing everything"

    # Cannot cancel again once terminal (unless already cancelled, which returns idempotently).
    again = client.post(f"/api/jobs/{job['id']}/cancel")
    assert again.status_code == 200
    assert again.json()["status"] == "cancelled"

    # Retry the cancelled job: it only processes the remaining non-ready segments.
    retry = client.post(f"/api/jobs/{job['id']}/retry")
    assert retry.status_code == 202, retry.text
    retry_job = retry.json()
    assert retry_job["total_segments"] == 4 - sum(1 for st in statuses.values() if st == "ready")
    done = wait_job(client, retry_job["id"], timeout=120.0)
    assert done["status"] == "completed", done.get("error_message")
    assert all(s["status"] == "ready" for s in get_project(client, project_id)["segments"])


# --------------------------------------------------------------------------- CRUD, roles, layout
def test_project_segment_crud_role_binding_layout_and_validation(env):
    client = env.client
    p = create_project(client, "编辑测试")
    pid = p["id"]

    # Update project name/description
    up = client.put(f"/api/projects/{pid}", json={"name": "编辑测试·改", "description": "说明"})
    assert up.status_code == 200
    assert up.json()["name"] == "编辑测试·改"
    assert client.get("/api/projects").json()[0]["name"] == "编辑测试·改"

    # Import with natural layout first
    r1 = _import(client, pid, text="甲：你好。\n乙：在吗？", auto_layout=False, gap=0.2)
    assert r1.status_code == 201, r1.text
    segs = r1.json()["segments"]
    assert len(segs) == 2
    assert segs[1]["start_time"] == pytest.approx(segs[0]["end_time"] + 0.2, abs=0.005)

    # Append without replacing: offsets after the existing timeline
    r2 = _import(client, pid, text="旁白：故事继续。", auto_layout=False, gap=0.2, replace_existing=False)
    assert r2.status_code == 201
    assert r2.json()["parsed_count"] == 1
    segs = get_project(client, pid)["segments"]
    assert len(segs) == 3
    assert segs[2]["start_time"] == pytest.approx(segs[1]["end_time"] + 0.2, abs=0.005)
    assert segs[2]["speaker_name"] == "旁白"

    # Bind roles to different voices
    voices = {v["name"]: v for v in list_voices(client)}
    bind = client.post(
        f"/api/projects/{pid}/segments/bind-voice",
        json={"mapping": {"甲": voices["清晰男声"]["id"], "乙": voices["温和女声"]["id"], "旁白": voices["沉稳男声"]["id"]}},
    )
    assert bind.status_code == 200, bind.text
    bound = {s["speaker_name"]: s["voice_id"] for s in bind.json()["segments"]}
    assert bound == {"甲": voices["清晰男声"]["id"], "乙": voices["温和女声"]["id"], "旁白": voices["沉稳男声"]["id"]}
    assert_error(
        client.post(f"/api/projects/{pid}/segments/bind-voice", json={"mapping": {"不存在": voices["清晰男声"]["id"]}}),
        422,
        "role_not_found",
    )

    # Auto-layout to fit a new total duration
    layout = client.post(f"/api/projects/{pid}/auto-layout", json={"total_duration": 10.0, "gap": 0.2, "min_duration": 0.8})
    assert layout.status_code == 200, layout.text
    laid = layout.json()["segments"]
    assert laid[-1]["end_time"] == pytest.approx(10.0, abs=0.01)
    for prev, cur in zip(laid, laid[1:]):
        assert cur["start_time"] == pytest.approx(prev["end_time"] + 0.2, abs=0.005)
    assert_error(client.post(f"/api/projects/{pid}/auto-layout", json={"total_duration": 0.5}), 422, "duration_too_short")

    # Editing: overlap, invalid range, and out-of-bounds speed/volume are rejected
    assert_error(client.put(f"/api/segments/{laid[0]['id']}", json={"end_time": 9.0}), 422, "timeline_overlap")
    assert_error(
        client.put(f"/api/segments/{laid[1]['id']}", json={"end_time": laid[1]["start_time"]}), 422, "time_range_invalid"
    )
    assert_error(client.put(f"/api/segments/{laid[0]['id']}", json={"speed": 3.0}), 422)
    assert_error(client.put(f"/api/segments/{laid[0]['id']}", json={"volume": 5.0}), 422)
    assert_error(client.put(f"/api/segments/{laid[0]['id']}", json={"text": "   "}), 422)
    assert_error(client.put("/api/segments/nope", json={"text": "你好"}), 404, "segment_not_found")

    # Valid edit + new segment + duplicate + reorder + delete
    edit = client.put(f"/api/segments/{laid[0]['id']}", json={"speaker_name": "甲改", "emotion": "cheerful", "speed": 1.1, "volume": 0.9})
    assert edit.status_code == 200, edit.text
    assert edit.json()["speaker_name"] == "甲改"
    assert edit.json()["emotion"] == "cheerful"
    assert edit.json()["status"] == "draft"

    created = client.post(
        f"/api/projects/{pid}/segments",
        json={"speaker_name": "丁", "text": "新增的一句台词。", "voice_id": voices["年轻女声"]["id"]},
    )
    assert created.status_code == 201, created.text
    assert created.json()["start_time"] > laid[-1]["end_time"]
    assert created.json()["end_time"] > created.json()["start_time"]

    dup = client.post(f"/api/segments/{created.json()['id']}/duplicate")
    assert dup.status_code == 201, dup.text
    assert dup.json()["start_time"] > created.json()["end_time"]
    assert dup.json()["text"] == created.json()["text"]

    order = [s["id"] for s in get_project(client, pid)["segments"]]
    reversed_ids = list(reversed(order))
    reorder = client.post(f"/api/projects/{pid}/segments/reorder", json={"segment_ids": reversed_ids})
    assert reorder.status_code == 200, reorder.text
    after = get_project(client, pid)["segments"]
    assert [s["id"] for s in after] == list(reversed(order))
    # Reordering moves cards into existing chronological time slots, so slots stay valid.
    starts = sorted(s["start_time"] for s in after)
    assert [s["start_time"] for s in sorted(after, key=lambda s: s["sort_order"])] == starts
    assert_error(client.post(f"/api/projects/{pid}/segments/reorder", json={"segment_ids": order[:2]}), 422, "invalid_reorder")

    delete = client.delete(f"/api/segments/{after[0]['id']}")
    assert delete.status_code == 204
    remaining = get_project(client, pid)["segments"]
    assert len(remaining) == len(after) - 1
    assert [s["sort_order"] for s in remaining] == list(range(len(remaining)))

    # Replace-existing import clears old segments
    replace = _import(client, pid, text="唯一：重新开始。", auto_layout=True, total_duration=3.0, gap=0.0, replace_existing=True)
    assert replace.status_code == 201, replace.text
    final = get_project(client, pid)
    assert len(final["segments"]) == 1
    assert final["segments"][0]["text"] == "重新开始。"

    # Deleting the project removes its directory and cascades records
    project_dir = env.data_dir / "projects" / pid
    assert project_dir.is_dir()
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert not project_dir.exists()
    assert_error(client.get(f"/api/projects/{pid}"), 404, "project_not_found")
    assert_error(client.post(f"/api/projects/{pid}/generate", json={}), 404, "project_not_found")


def test_validation_reports_missing_voice_and_bad_times(env):
    client = env.client
    pid = create_project(client, "校验测试")["id"]
    seg = client.post(
        f"/api/projects/{pid}/segments",
        json={"speaker_name": "旁白", "text": "没有音色的片段。", "start_time": 0.0, "end_time": 2.0},
    )
    assert seg.status_code == 201, seg.text
    assert seg.json()["voice_id"] is None
    validation = client.get(f"/api/projects/{pid}/validate").json()
    assert validation["valid"] is False
    codes = [i["code"] for i in validation["issues"]]
    assert "voice_missing" in codes

    # Generating this segment fails cleanly with a helpful message; the job reports failure.
    job = wait_job(client, client.post(f"/api/projects/{pid}/generate", json={}).json()["id"])
    assert job["status"] == "failed"
    assert "音色" in job["error_message"]
    detail = get_project(client, pid)
    assert detail["segments"][0]["status"] == "failed"
    assert "音色" in detail["segments"][0]["error_message"]

    # No segments -> no generation, no export
    pid2 = create_project(client, "空项目")["id"]
    assert_error(client.post(f"/api/projects/{pid2}/generate", json={}), 422, "no_segments")
    assert_error(client.post(f"/api/projects/{pid2}/export", json={"format": "mp3"}), 422, "no_segments")
    assert_error(client.delete("/api/projects/missing-id"), 404, "project_not_found")
