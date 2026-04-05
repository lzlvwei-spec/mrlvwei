from __future__ import annotations

import pytest

from config import Settings
from schemas.common import NodeName
from schemas.model_registry import ModelRegisterRequest
from services.model_registry import ModelRegistryService
from services.model_resolver import ModelResolver
from services.openai_client import OpenAIResponsesClient
from services.persistence import PersistenceService


def test_model_registry_can_be_loaded(temp_env):
    settings = Settings()
    settings.ensure_directories()
    registry_service = ModelRegistryService(
        settings=settings,
        persistence=PersistenceService(settings),
    )

    registry = registry_service.load_registry()

    assert registry.default_model_name == "deepseek-reasoner"
    assert "deepseek-reasoner" in registry.models
    assert "doubao-seed-2-0-pro-260215" in registry.models
    assert "claude-sonnet-4-6" in registry.models
    assert registry.models["deepseek-reasoner"].provider == "deepseek"
    assert registry.models["doubao-seed-2-0-pro-260215"].provider == "volcengine"
    assert registry.models["claude-sonnet-4-6"].provider == "anthropic"


def test_model_switching_updates_current_default_model(temp_env):
    settings = Settings()
    settings.ensure_directories()
    persistence = PersistenceService(settings)
    resolver = ModelResolver(settings=settings, persistence=persistence)

    response = resolver.select_default_model("doubao-seed-2-0-pro-260215")

    assert response.success is True
    assert response.current_default_model_name == "doubao-seed-2-0-pro-260215"
    assert response.selected_model.provider == "volcengine"
    assert response.selected_model.api_key_configured is True
    assert resolver.get_current_default_model_name() == "doubao-seed-2-0-pro-260215"


def test_model_switching_requires_api_key(temp_env, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DAF_DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DAF_ARK_API_KEY", raising=False)
    settings = Settings(
        deepseek_api_key=None,
        ark_api_key=None,
    )
    settings.ensure_directories()
    persistence = PersistenceService(settings)
    resolver = ModelResolver(settings=settings, persistence=persistence)

    with pytest.raises(ValueError, match="无法启用该模型"):
        resolver.select_default_model("doubao-seed-2-0-pro-260215")

    assert resolver.get_current_default_model_name() == "deepseek-reasoner"


def test_provider_adapter_uses_selected_model(temp_env):
    settings = Settings()
    settings.ensure_directories()
    persistence = PersistenceService(settings)
    resolver = ModelResolver(settings=settings, persistence=persistence)
    resolver.select_default_model("doubao-seed-2-0-pro-260215")
    client = OpenAIResponsesClient(settings=settings, model_resolver=resolver)

    runtime_model = client.resolve_runtime_model()

    assert client.get_model_for_node(NodeName.commercial_adapter) == "doubao-seed-2-0-pro-260215"
    assert runtime_model.provider == "volcengine"
    assert runtime_model.base_url == "https://ark.cn-beijing.volces.com/api/v3"


def test_provider_adapter_uses_selected_claude_model(temp_env):
    settings = Settings()
    settings.ensure_directories()
    persistence = PersistenceService(settings)
    resolver = ModelResolver(settings=settings, persistence=persistence)
    resolver.select_default_model("claude-sonnet-4-6")
    client = OpenAIResponsesClient(settings=settings, model_resolver=resolver)

    runtime_model = client.resolve_runtime_model()

    assert client.get_model_for_node(NodeName.episode_planner) == "claude-sonnet-4-6"
    assert runtime_model.provider == "anthropic"
    assert runtime_model.base_url == "https://aicoding.2233.ai"


def test_provider_adapter_builds_provider_specific_urls(temp_env):
    settings = Settings()
    settings.ensure_directories()
    persistence = PersistenceService(settings)
    resolver = ModelResolver(settings=settings, persistence=persistence)
    client = OpenAIResponsesClient(settings=settings, model_resolver=resolver)

    deepseek_runtime = client.resolve_runtime_model("deepseek-reasoner")
    claude_runtime = client.resolve_runtime_model("claude-sonnet-4-6")

    assert client._build_curl_chat_url(deepseek_runtime) == "https://api.deepseek.com/chat/completions"
    assert client._build_anthropic_messages_url(claude_runtime) == "https://aicoding.2233.ai/v1/messages"


def test_provider_adapter_uses_reasoning_content_when_content_is_empty(temp_env):
    settings = Settings()
    settings.ensure_directories()
    persistence = PersistenceService(settings)
    resolver = ModelResolver(settings=settings, persistence=persistence)
    client = OpenAIResponsesClient(settings=settings, model_resolver=resolver)

    payload = {
        "choices": [
            {
                "message": {
                    "content": "",
                    "reasoning_content": "测试通过",
                }
            }
        ]
    }

    assert client._extract_chat_text_from_payload(payload) == "测试通过"


def test_model_registry_supports_register_and_delete(temp_env):
    settings = Settings()
    settings.ensure_directories()
    persistence = PersistenceService(settings)
    resolver = ModelResolver(settings=settings, persistence=persistence)

    register_response = resolver.register_model(
        ModelRegisterRequest(
            model_name="claude-haiku-4-5",
            provider="anthropic",
            base_url="https://api.anthropic.com/v1/",
            api_key_env_name="DAF_ANTHROPIC_API_KEY",
            supports_structured_output=True,
            supports_reasoning=False,
            is_enabled=True,
        )
    )

    assert register_response.success is True
    assert register_response.model.model_name == "claude-haiku-4-5"
    assert register_response.model.provider == "anthropic"

    models = resolver.list_models().models
    assert any(item.model_name == "claude-haiku-4-5" for item in models)

    delete_response = resolver.delete_model("claude-haiku-4-5")
    assert delete_response.success is True
    assert delete_response.deleted_model_name == "claude-haiku-4-5"
    assert not any(item.model_name == "claude-haiku-4-5" for item in resolver.list_models().models)
