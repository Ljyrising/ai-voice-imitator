"""Pytest fixtures: isolated temp data dir + FastAPI TestClient (mock provider, inline worker)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def make_env(tmp_path):
    """Factory creating isolated app instances with a temp data directory."""
    stack: list[TestClient] = []
    counter = {"n": 0}

    def _make(**overrides):
        counter["n"] += 1
        params = dict(
            data_dir=tmp_path / f"data_{counter['n']}",
            database_url=None,
            task_backend="inline",
            redis_url=None,
            tts_provider="mock",
            asr_enabled=False,
            mock_delay_seconds=0.0,
            cleanup_interval_minutes=600,
            log_level="WARNING",
        )
        params.update(overrides)
        settings = Settings(_env_file=None, **params)
        app = create_app(settings)
        cm = TestClient(app)
        client = cm.__enter__()
        stack.append(cm)
        return SimpleNamespace(client=client, settings=settings, data_dir=settings.resolved_data_dir, app=app)

    yield _make
    for cm in reversed(stack):
        cm.__exit__(None, None, None)


@pytest.fixture()
def env(make_env):
    return make_env()
