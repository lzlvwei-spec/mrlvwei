from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from config import get_settings


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def temp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    model_registry_copy = tmp_path / "model_registry.yaml"
    model_registry_copy.write_text(
        (PROJECT_ROOT / "model_registry.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.setenv("DAF_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("DAF_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("DAF_PROMPT_DIR", str(PROJECT_ROOT / "prompts"))
    monkeypatch.setenv("DAF_BUSINESS_RULES_DIR", str(PROJECT_ROOT / "business_rules"))
    monkeypatch.setenv("DAF_SAMPLE_DATA_DIR", str(PROJECT_ROOT / "data" / "samples"))
    monkeypatch.setenv("DAF_MODEL_REGISTRY_PATH", str(model_registry_copy))
    monkeypatch.setenv("DAF_ENABLE_WINDOWS_ENV_LOOKUP", "false")
    monkeypatch.setenv("DAF_DEEPSEEK_API_KEY", "test-deepseek-key")
    monkeypatch.setenv("DAF_ARK_API_KEY", "test-ark-key")
    monkeypatch.setenv("DAF_ANTHROPIC_API_KEY", "test-anthropic-key")
    monkeypatch.setenv("DAF_IP_DECOMPOSER_GENERATION_MODE", "heuristic")
    monkeypatch.setenv("DAF_PROJECT_EVALUATOR_GENERATION_MODE", "heuristic")
    monkeypatch.setenv("DAF_STORY_SANITIZER_GENERATION_MODE", "heuristic")
    monkeypatch.setenv("DAF_COMMERCIAL_ADAPTER_GENERATION_MODE", "heuristic")
    monkeypatch.setenv("DAF_EPISODE_PLANNER_GENERATION_MODE", "heuristic")
    monkeypatch.setenv("DAF_SCRIPT_WRITER_GENERATION_MODE", "heuristic")
    monkeypatch.setenv("DAF_QA_GROWTH_GENERATION_MODE", "heuristic")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def sample_file_path() -> Path:
    return PROJECT_ROOT / "data" / "samples" / "sample_novel.txt"


@pytest.fixture
def client(temp_env: Path) -> TestClient:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
