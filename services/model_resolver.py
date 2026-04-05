from __future__ import annotations

from config import Settings, get_settings
from schemas.model_registry import (
    ConnectivityCheck,
    ModelCredentialResponse,
    ModelDeleteResponse,
    ModelConnectivityTestResponse,
    ModelListResponse,
    ModelRegisterRequest,
    ModelRegisterResponse,
    ModelSelectResponse,
    RegisteredModel,
    RuntimeModelSummary,
)
from services.model_registry import ModelRegistryService
from services.persistence import PersistenceService


class ModelResolver:
    SECRET_PREFIX = "secret::"

    def __init__(
        self,
        settings: Settings | None = None,
        persistence: PersistenceService | None = None,
        registry_service: ModelRegistryService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.persistence = persistence or PersistenceService(self.settings)
        self.registry_service = registry_service or ModelRegistryService(
            self.settings,
            self.persistence,
        )

    def list_models(self) -> ModelListResponse:
        registry = self.registry_service.load_registry()
        current_name = self.get_current_default_model_name()
        return ModelListResponse(
            current_default_model_name=current_name,
            models=[
                self._to_runtime_summary(model, current_name=current_name)
                for model in registry.models.values()
            ],
        )

    def get_current_default_model_name(self) -> str:
        registry = self.registry_service.load_registry()
        persisted = self.registry_service.get_persisted_default_model_name()
        if persisted and persisted in registry.models:
            return persisted
        if self.settings.default_model_name and self.settings.default_model_name in registry.models:
            return self.settings.default_model_name
        return registry.default_model_name

    def resolve_current_model(self) -> RegisteredModel:
        return self.registry_service.get_registered_model(self.get_current_default_model_name())

    def resolve_model(self, model_name: str | None = None) -> RegisteredModel:
        if model_name:
            return self.registry_service.get_registered_model(model_name)
        return self.resolve_current_model()

    def select_default_model(self, model_name: str) -> ModelSelectResponse:
        model = self.registry_service.get_registered_model(model_name)
        if not model.is_enabled:
            raise ValueError(f"Model is disabled and cannot be selected: {model_name}")
        if not self.is_api_key_configured(model):
            raise ValueError("未配置 API key，无法启用该模型")
        self.registry_service.set_persisted_default_model_name(model_name)
        selected = self._to_runtime_summary(model, current_name=model_name)
        return ModelSelectResponse(
            success=True,
            current_default_model_name=model_name,
            selected_model=selected,
            message=f"已切换当前默认模型：{model_name}",
        )

    def register_model(self, body: ModelRegisterRequest) -> ModelRegisterResponse:
        model = RegisteredModel(**body.model_dump())
        action = self.registry_service.upsert_model(model)
        current_name = self.get_current_default_model_name()
        return ModelRegisterResponse(
            success=True,
            current_default_model_name=current_name,
            model=self._to_runtime_summary(model, current_name=current_name),
            message=(
                f"模型项已更新：{model.model_name}"
                if action == "updated"
                else f"模型项已新增：{model.model_name}"
            ),
        )

    def delete_model(self, model_name: str) -> ModelDeleteResponse:
        current_name = self.get_current_default_model_name()
        if model_name == current_name:
            raise ValueError("当前默认模型正在使用中，请先切换到其他模型后再删除。")

        next_default_name = self.registry_service.delete_model(
            model_name,
            fallback_default_name=current_name,
        )
        return ModelDeleteResponse(
            success=True,
            current_default_model_name=next_default_name,
            deleted_model_name=model_name,
            message=f"模型项已删除：{model_name}",
        )

    def is_api_key_configured(self, model: RegisteredModel) -> bool:
        return bool(self.get_api_key_for_model(model))

    def get_api_key_for_model(self, model: RegisteredModel) -> str | None:
        value = self.settings.lookup_api_key(model.api_key_env_name)
        if value:
            return value
        return self.persistence.get_app_setting(self._secret_key(model.api_key_env_name))

    def save_api_key_for_model(self, model_name: str, api_key: str) -> ModelCredentialResponse:
        model = self.registry_service.get_registered_model(model_name)
        cleaned = api_key.strip()
        if not cleaned:
            raise ValueError("API key 不能为空。")
        self.persistence.set_app_setting(self._secret_key(model.api_key_env_name), cleaned)
        return ModelCredentialResponse(
            success=True,
            model_name=model.model_name,
            api_key_configured=True,
            message=f"已保存 {model.model_name} 的 API key。",
        )

    def delete_api_key_for_model(self, model_name: str) -> ModelCredentialResponse:
        model = self.registry_service.get_registered_model(model_name)
        self.persistence.delete_app_setting(self._secret_key(model.api_key_env_name))
        return ModelCredentialResponse(
            success=True,
            model_name=model.model_name,
            api_key_configured=self.is_api_key_configured(model),
            message=f"已清除 {model.model_name} 在本应用中保存的 API key。",
        )

    @classmethod
    def _secret_key(cls, env_name: str) -> str:
        return f"{cls.SECRET_PREFIX}{env_name}"

    def _to_runtime_summary(
        self,
        model: RegisteredModel,
        *,
        current_name: str,
    ) -> RuntimeModelSummary:
        return RuntimeModelSummary(
            model_name=model.model_name,
            provider=model.provider,
            base_url=model.base_url,
            api_key_env_name=model.api_key_env_name,
            supports_structured_output=model.supports_structured_output,
            supports_reasoning=model.supports_reasoning,
            is_enabled=model.is_enabled,
            api_key_configured=self.is_api_key_configured(model),
            is_current_default=model.model_name == current_name,
        )
