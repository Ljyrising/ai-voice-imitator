"""Voice library API tests: presets, upload validation, cloning, update, delete cleanup."""
from __future__ import annotations

from pathlib import Path

import pytest

from utils import assert_error, list_voices, make_media, voice_named, write_tone_wav

ALLOWED_PRESET_ORDER = ["温和女声", "清晰男声", "年轻女声", "沉稳男声"]


def _upload(
    client,
    *,
    content: bytes,
    filename: str,
    name: str = "我的克隆音色",
    consent: bool = True,
    delete_original: bool = True,
    reference_text: str = "",
):
    return client.post(
        "/api/voices/clone",
        data={
            "name": name,
            "consent_confirmed": "true" if consent else "false",
            "delete_original": "true" if delete_original else "false",
            "reference_text": reference_text,
        },
        files={"file": (filename, content, "application/octet-stream")},
    )


# --------------------------------------------------------------------------- presets
def test_four_preset_voices_seeded_in_friendly_order_with_preview(env):
    voices = list_voices(env.client)
    presets = [v for v in voices if v["type"] == "preset"]
    assert [v["name"] for v in presets] == ALLOWED_PRESET_ORDER
    for voice in presets:
        assert voice["description"]
        assert voice["scenario"]
        assert voice["reference_text"]
        assert voice["consent_confirmed"] is True
        assert voice["sample_duration"] > 0
        assert voice["preview_url"]
        preview = env.client.get(voice["preview_url"])
        assert preview.status_code == 200
        assert preview.headers["content-type"].startswith("audio/wav")
        assert len(preview.content) > 1000


# --------------------------------------------------------------------------- upload validation
def test_clone_requires_consent(env, tmp_path):
    audio = make_media(tmp_path / "ref.wav", seconds=9.0, fmt="wav")
    resp = _upload(env.client, content=audio.read_bytes(), filename="ref.wav", consent=False)
    err = assert_error(resp, 422, "consent_required")
    assert "授权" in err["message"] or "同意" in err["message"]
    assert len(list_voices(env.client)) == 4


def test_clone_rejects_unsupported_extension(env):
    resp = _upload(env.client, content=b"not audio", filename="voice.ogg")
    assert_error(resp, 422, "unsupported_file_type")


def test_clone_rejects_fake_audio_content(env):
    resp = _upload(env.client, content=b"this is definitely not an mp3 file", filename="fake.mp3")
    assert_error(resp, 422, "invalid_audio_file")


def test_clone_rejects_container_mismatch(env, tmp_path):
    # Real WAV bytes disguised with .mp3 extension.
    wav = make_media(tmp_path / "real.wav", seconds=9.0, fmt="wav")
    resp = _upload(env.client, content=wav.read_bytes(), filename="disguised.mp3")
    err = assert_error(resp, 422, "media_type_mismatch")
    assert "实际" in err["message"] or "格式" in err["message"]


def test_clone_rejects_too_short_audio(env, tmp_path):
    short = make_media(tmp_path / "short.mp3", seconds=3.0, fmt="mp3")
    resp = _upload(env.client, content=short.read_bytes(), filename="short.mp3")
    err = assert_error(resp, 422, "audio_too_short")
    assert err["details"]["min_seconds"] == 5.0


def test_clone_rejects_too_long_audio(env, tmp_path):
    long_wav = write_tone_wav(tmp_path / "long.wav", 62.0, lead_silence=0.5, tail_silence=0.5)
    resp = _upload(env.client, content=long_wav.read_bytes(), filename="long.wav")
    err = assert_error(resp, 422, "audio_too_long")
    assert err["details"]["max_seconds"] == 60.0


def test_clone_rejects_oversized_upload(make_env, tmp_path):
    env = make_env(max_upload_mb=1)
    big = b"\x00" * (1024 * 1024 + 4096)
    resp = _upload(env.client, content=big, filename="big.mp3")
    err = assert_error(resp, 413, "file_too_large")
    assert "1 MB" in err["message"]
    # No partial temp upload may be left behind.
    leftovers = [p for p in env.settings.uploads_dir.iterdir()]
    assert leftovers == []


def test_clone_rejects_empty_file(env):
    resp = _upload(env.client, content=b"", filename="empty.mp3")
    assert_error(resp, 422, "empty_file")


def test_clone_rejects_silent_audio(env, tmp_path):
    silent = write_tone_wav(tmp_path / "silence.wav", 9.0, amplitude=0.0)
    resp = _upload(env.client, content=silent.read_bytes(), filename="silence.wav")
    assert_error(resp, 422, "no_voice_detected")


# --------------------------------------------------------------------------- successful cloning
@pytest.mark.parametrize("fmt", ["mp3", "wav", "m4a"])
def test_clone_accepts_supported_formats_and_cleans_temp(env, tmp_path, fmt):
    audio = make_media(tmp_path / f"ref.{fmt}", seconds=10.0, fmt=fmt)
    resp = _upload(
        env.client,
        content=audio.read_bytes(),
        filename=f"参考音频.{fmt}",
        name=f"我的音色-{fmt}",
        reference_text="这是参考音频里说出的文字。",
    )
    assert resp.status_code == 201, resp.text
    voice = resp.json()
    assert voice["type"] == "cloned"
    assert voice["name"] == f"我的音色-{fmt}"
    assert voice["reference_text"] == "这是参考音频里说出的文字。"
    assert voice["consent_confirmed"] is True
    assert voice["delete_original_after_generation"] is True
    assert voice["sample_duration"] >= 5.0
    assert voice["preview_url"]
    preview = env.client.get(voice["preview_url"])
    assert preview.status_code == 200

    voice_dir = env.data_dir / "voices" / voice["id"]
    assert (voice_dir / "reference.wav").is_file()
    assert not (voice_dir / f"original.{fmt}").exists()
    # Temp upload + work directory must be cleaned up.
    tmp_entries = [p.name for p in env.settings.uploads_dir.iterdir()]
    assert not any(n.startswith("upload_") for n in tmp_entries), tmp_entries
    assert not any(n.startswith("work_") for n in tmp_entries), tmp_entries

    voices = list_voices(env.client)
    cloned = [v for v in voices if v["type"] == "cloned"]
    assert [v["id"] for v in cloned] == [voice["id"]]
    assert voices[-1]["id"] == voice["id"]  # cloned voices sort after presets


def test_clone_keep_original_upload_when_requested(env, tmp_path):
    audio = make_media(tmp_path / "ref.mp3", seconds=9.0, fmt="mp3")
    resp = _upload(
        env.client,
        content=audio.read_bytes(),
        filename="ref.mp3",
        name="保留原始文件",
        delete_original=False,
        reference_text="保留原始上传文件测试。",
    )
    assert resp.status_code == 201, resp.text
    voice = resp.json()
    voice_dir = env.data_dir / "voices" / voice["id"]
    assert (voice_dir / "reference.wav").is_file()
    assert (voice_dir / "original.mp3").is_file()
    assert voice["delete_original_after_generation"] is False


def test_clone_without_reference_text_warns_when_asr_disabled(env, tmp_path):
    audio = make_media(tmp_path / "ref.wav", seconds=9.0, fmt="wav")
    resp = _upload(env.client, content=audio.read_bytes(), filename="ref.wav", name="无参考文本")
    assert resp.status_code == 201, resp.text
    voice = resp.json()
    assert voice["reference_text"] == ""
    assert voice["warnings"], "missing reference text should be surfaced as a warning"
    assert any("参考文本" in w for w in voice["warnings"])


def test_clone_recommended_duration_warnings(env, tmp_path):
    # 6.5s is allowed but shorter than the recommended 8s.
    short = make_media(tmp_path / "short6.wav", seconds=6.5, fmt="wav")
    resp = _upload(
        env.client, content=short.read_bytes(), filename="short6.wav", name="偏短音色", reference_text="短音频参考文本。"
    )
    assert resp.status_code == 201, resp.text
    assert any("8 秒" in w for w in resp.json()["warnings"])

    # 20s is allowed but longer than recommended 15s, and gets auto-cropped.
    long = make_media(tmp_path / "long20.wav", seconds=20.0, fmt="wav")
    resp2 = _upload(
        env.client, content=long.read_bytes(), filename="long20.wav", name="偏长音色", reference_text="长音频参考文本。"
    )
    assert resp2.status_code == 201, resp2.text
    warned = " ".join(resp2.json()["warnings"])
    assert "15 秒" in warned or "清晰" in warned
    assert resp2.json()["sample_duration"] <= 12.0


def test_clone_ignores_uploaded_filename_for_storage_path(env, tmp_path):
    audio = make_media(tmp_path / "ref.wav", seconds=9.0, fmt="wav")
    resp = _upload(
        env.client,
        content=audio.read_bytes(),
        filename="../../evil reflected.wav",
        name="路径穿越测试",
        reference_text="路径穿越测试文本。",
    )
    assert resp.status_code == 201, resp.text
    voice = resp.json()
    voice_dir = env.data_dir / "voices" / voice["id"]
    assert voice_dir.is_dir()
    # Nothing may be written outside the data directory (e.g. parent of data dir).
    assert not (env.data_dir / "evil reflected.wav").exists()
    assert not (env.data_dir.parent / "evil reflected.wav").exists()
    assert not (env.data_dir.parent / "evil.wav").exists()


# --------------------------------------------------------------------------- update / delete
def test_update_cloned_voice_and_protect_presets(env, tmp_path):
    audio = make_media(tmp_path / "ref.wav", seconds=9.0, fmt="wav")
    voice = _upload(
        env.client, content=audio.read_bytes(), filename="ref.wav", name="旧名称", reference_text="旧文本。"
    ).json()
    resp = env.client.put(
        f"/api/voices/{voice['id']}",
        json={"name": "新名称", "description": "新的简介", "reference_text": "核对后的参考文本。"},
    )
    assert resp.status_code == 200, resp.text
    updated = resp.json()
    assert updated["name"] == "新名称"
    assert updated["description"] == "新的简介"
    assert updated["reference_text"] == "核对后的参考文本。"

    preset = voice_named(env.client, "温和女声")
    err = assert_error(env.client.put(f"/api/voices/{preset['id']}", json={"name": "改名"}), 403, "preset_voice_protected")
    assert "预设" in err["message"]
    assert_error(env.client.delete(f"/api/voices/{preset['id']}"), 403, "preset_voice_protected")
    assert_error(env.client.put("/api/voices/does-not-exist", json={"name": "x"}), 404, "voice_not_found")


def test_delete_voice_cleans_reference_and_cache_files(env, tmp_path):
    audio = make_media(tmp_path / "ref.wav", seconds=9.0, fmt="wav")
    resp = _upload(
        env.client,
        content=audio.read_bytes(),
        filename="ref.wav",
        name="待删除音色",
        delete_original=False,
        reference_text="待删除文本。",
    )
    voice = resp.json()
    voice_dir = env.data_dir / "voices" / voice["id"]
    cache_dir = env.data_dir / "cache" / "tts" / voice["id"]
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "dummy.wav").write_bytes(b"RIFFfake")
    assert voice_dir.is_dir()

    delete = env.client.delete(f"/api/voices/{voice['id']}")
    assert delete.status_code == 204, delete.text
    assert not voice_dir.exists()
    assert not cache_dir.exists()
    assert all(v["id"] != voice["id"] for v in list_voices(env.client))
    assert_error(env.client.delete(f"/api/voices/{voice['id']}"), 404, "voice_not_found")
    assert_error(env.client.get(f"/api/voices/{voice['id']}/preview"), 404, "voice_not_found")


def test_delete_voice_in_use_is_rejected(env, tmp_path):
    audio = make_media(tmp_path / "ref.wav", seconds=9.0, fmt="wav")
    voice = _upload(env.client, content=audio.read_bytes(), filename="ref.wav", name="使用中的音色", reference_text="文本。").json()
    project = env.client.post("/api/projects", json={"name": "占用测试"}).json()
    seg = env.client.post(
        f"/api/projects/{project['id']}/segments",
        json={"speaker_name": "旁白", "text": "你好。", "voice_id": voice["id"], "start_time": 0.0, "end_time": 2.0},
    ).json()
    err = assert_error(env.client.delete(f"/api/voices/{voice['id']}"), 409, "voice_in_use")
    assert err["details"]["segment_count"] == 1
    # Rebinding or deleting the segment releases the voice.
    assert env.client.delete(f"/api/segments/{seg['id']}").status_code == 204
    assert env.client.delete(f"/api/voices/{voice['id']}").status_code == 204
