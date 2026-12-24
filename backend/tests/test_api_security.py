"""API hardening tests: unified errors, validation details, traversal guards, cleanup, deletion."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from app.errors import AppError
from app.services.storage import ensure_within_root, remove_tree, resolve_rel_path, sanitize_filename, to_rel_path
from utils import assert_error, create_project, get_project, wait_job


# --------------------------------------------------------------------------- error contract
def test_unified_error_payload_for_common_failures(env):
    client = env.client

    err = assert_error(client.get("/api/projects/does-not-exist"), 404, "project_not_found")
    assert "不存在" in err["message"]

    err = assert_error(client.get("/api/not-a-real-endpoint"), 404, "not_found")
    assert err["message"]

    err = assert_error(client.delete("/api/health"), 405, "method_not_allowed")
    assert "方法" in err["message"]

    err = assert_error(client.get("/api/files/no-such-asset"), 404, "file_not_found")
    assert err["message"]
    assert_error(client.get("/api/jobs/no-such-job"), 404, "job_not_found")
    assert_error(client.get("/api/segments/no-such/audio"), 404, "segment_not_found")
    assert_error(client.post("/api/jobs/no-such-job/retry"), 404, "job_not_found")
    # Unknown voice id on an import is rejected.
    pid = create_project(client, "错误格式")["id"]
    err = assert_error(client.put(f"/api/projects/{pid}", json={"name": "   "}), 422, "validation_error")
    assert "error" in err["details"][0] or "message" in err["details"][0]


def test_validation_errors_are_422_with_field_details(env):
    client = env.client

    resp = client.post("/api/projects", json={"name": ""})
    err = assert_error(resp, 422, "validation_error")
    assert err["details"]
    assert err["details"][0]["field"] == "name"
    assert "不能为空" in err["details"][0]["message"]
    assert err["details"][0]["message"] in err["message"]

    resp = client.post("/api/projects", json={"name": "x" * 200})
    err = assert_error(resp, 422, "validation_error")
    assert "不能超过 100 个字符" in err["details"][0]["message"]

    pid = create_project(client, "参数校验")["id"]
    resp = client.post(f"/api/projects/{pid}/segments/import", json={"text": "   "})
    err = assert_error(resp, 422, "validation_error")
    assert "导入文本不能为空" in err["details"][0]["message"]

    resp = client.post(f"/api/projects/{pid}/segments/import", json={"text": "你好", "total_duration": -5})
    assert_error(resp, 422, "validation_error")

    resp = client.post(
        f"/api/projects/{pid}/segments",
        json={"speaker_name": "甲", "text": "你好", "start_time": 0, "end_time": 2, "speed": 5.0},
    )
    assert_error(resp, 422, "validation_error")

    # Malformed JSON body
    resp = client.post("/api/projects", content="{not json", headers={"Content-Type": "application/json"})
    assert resp.status_code == 422
    assert "error" in resp.json()

    # Required form field missing on upload
    resp = client.post("/api/voices/clone", data={"name": "x"})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_error_responses_never_leak_internal_paths(env):
    client = env.client
    resp = client.get("/api/projects/missing")
    body = resp.text
    assert "Traceback" not in body
    assert str(env.data_dir) not in body
    assert "app.db" not in body


def test_security_headers_present(env):
    client = env.client
    resp = client.get("/api/health")
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("referrer-policy") == "no-referrer"
    assert resp.headers.get("x-frame-options") == "SAMEORIGIN"
    assert resp.headers.get("x-content-type-options") == "nosniff"

    # CORS preflight from the configured dev origin
    preflight = client.options(
        "/api/projects",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"


# --------------------------------------------------------------------------- storage guards
def test_storage_helpers_block_path_traversal(env, tmp_path):
    settings = env.settings
    root = settings.resolved_data_dir.resolve()
    assert root.is_dir()

    for bad in ("../outside.wav", "projects/../../outside.wav", "/etc/passwd", "C:/Windows/win.ini"):
        with pytest.raises(AppError) as exc:
            resolve_rel_path(bad, settings)
        assert exc.value.code == "invalid_path"

    outside = tmp_path / "outside"
    outside.mkdir(exist_ok=True)
    with pytest.raises(AppError) as exc:
        to_rel_path(outside / "x.wav", settings)
    assert exc.value.code == "invalid_path"
    with pytest.raises(AppError):
        ensure_within_root(root.parent, settings)

    # remove_tree must never delete the data root itself or anything outside it.
    assert remove_tree(root, settings) is False
    assert root.is_dir()
    assert remove_tree(root.parent, settings) is False
    assert remove_tree(outside, settings) is False
    assert outside.is_dir()

    # A valid nested relative path resolves inside the data dir.
    nested = root / "projects" / "abc" / "segments" / "a.wav"
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_bytes(b"data")
    assert resolve_rel_path("projects/abc/segments/a.wav", settings) == nested
    assert to_rel_path(nested, settings) == "projects/abc/segments/a.wav"


def test_sanitize_filename_strips_unsafe_characters():
    assert sanitize_filename('a/b\\c:d*e?f"g<h>i|j') == "abcdefghij"
    assert sanitize_filename("   ") == "audio"
    assert sanitize_filename("   ", fallback="fallback") == "fallback"
    assert sanitize_filename("....", fallback="fallback") == "fallback"
    long_name = "长" * 100
    assert len(sanitize_filename(long_name, max_length=20)) == 20
    assert sanitize_filename("雨夜 书店") == "雨夜 书店"


def test_files_endpoint_rejects_traversal_like_ids(env):
    client = env.client
    # URL-encoded traversal attempts must resolve to a plain 404, never a filesystem read.
    for raw in ("..%2F..%2Fapp.db", "..%5C..%5Capp.db", "%2e%2e%2fapp.db", "....//app.db"):
        resp = client.get(f"/api/files/{raw}")
        assert resp.status_code == 404, f"{raw}: {resp.status_code} {resp.text[:200]}"
        payload = resp.json()
        assert payload["error"]["code"] in {"file_not_found", "not_found"}
        assert "SQLite format" not in resp.text


# --------------------------------------------------------------------------- cleanup & deletion
def test_cleanup_removes_only_stale_temp_files(env):
    client = env.client
    settings = env.settings
    uploads = settings.uploads_dir
    uploads.mkdir(parents=True, exist_ok=True)
    old_ts = time.time() - 48 * 3600
    new_ts = time.time()

    old_file = uploads / "upload_old.mp3"
    old_file.write_bytes(b"old" * 100)
    os.utime(old_file, (old_ts, old_ts))
    fresh_file = uploads / "upload_fresh.mp3"
    fresh_file.write_bytes(b"fresh")
    os.utime(fresh_file, (new_ts, new_ts))

    old_dir = uploads / "work_old"
    (old_dir / "sub").mkdir(parents=True, exist_ok=True)
    (old_dir / "sub" / "a.wav").write_bytes(b"x" * 50)
    for p in [old_dir, old_dir / "sub", old_dir / "sub" / "a.wav"]:
        os.utime(p, (old_ts, old_ts))

    project = create_project(client, "清理测试")
    work = settings.projects_dir / project["id"] / "work"
    work.mkdir(parents=True, exist_ok=True)
    stale_mix = work / "stale_mix.wav"
    stale_mix.write_bytes(b"stale")
    os.utime(stale_mix, (old_ts, old_ts))
    fresh_seg = work / "fresh_seg.wav"
    fresh_seg.write_bytes(b"fresh")
    os.utime(fresh_seg, (new_ts, new_ts))
    stale_subdir = work / "old_fitwork"
    stale_subdir.mkdir()
    (stale_subdir / "x.wav").write_bytes(b"x")
    os.utime(stale_subdir, (old_ts, old_ts))

    resp = client.post("/api/maintenance/cleanup")
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert result["removed_files"] >= 2
    assert result["removed_dirs"] >= 2
    assert result["removed_bytes"] > 0

    assert not old_file.exists() and not old_dir.exists()
    assert not stale_mix.exists() and not stale_subdir.exists()
    assert fresh_file.exists() and fresh_seg.exists()
    # Project records are untouched by temp cleanup.
    assert get_project(client, project["id"])["name"] == "清理测试"


def test_deleting_project_removes_generated_and_export_files(env):
    client = env.client
    settings = env.settings
    project = create_project(client, "删除清理测试")
    pid = project["id"]
    imported = client.post(
        f"/api/projects/{pid}/segments/import",
        json={"text": "甲：你好。\n乙：再见。", "auto_layout": True, "total_duration": 5.0, "gap": 0.1},
    )
    assert imported.status_code == 201, imported.text
    job = wait_job(client, client.post(f"/api/projects/{pid}/generate", json={}).json()["id"])
    assert job["status"] == "completed", job.get("error_message")
    detail = get_project(client, pid)
    mix_url = detail["latest_mix_url"]
    assert mix_url
    mix_asset_id = detail["latest_mix_asset_id"]
    assert client.get(mix_url).status_code == 200

    exported = client.post(f"/api/projects/{pid}/export", json={"format": "srt"})
    assert exported.status_code == 200, exported.text
    srt_asset = exported.json()["files"][0]
    assert client.get(srt_asset["download_url"]).status_code == 200

    project_dir = settings.projects_dir / pid
    export_dir = settings.exports_dir / pid
    assert project_dir.is_dir() and export_dir.is_dir()
    assert any(project_dir.rglob("*.wav"))
    assert any(export_dir.glob("*.srt"))

    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert not project_dir.exists()
    assert not export_dir.exists()
    # Previously issued file links now return a clean 404 instead of a server error.
    assert_error(client.get(mix_url), 404, "file_not_found")
    assert_error(client.get(srt_asset["download_url"]), 404, "file_not_found")
