from __future__ import annotations

from config import Settings, get_settings
from schemas.model_registry import ModelRegistryDocument, RegisteredModel
from services.persistence import PersistenceService
from yaml import safe_dump, safe_load


class ModelRegistryService:
    CURRENT_DEFAULT_MODEL_KEY = "current_default_model_name"

    def __init__(
        self,
        settings: Settings | None = None,
        persistence: PersistenceService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.persistence = persistence or PersistenceService(self.settings)

    def load_registry(self) -> ModelRegistryDocument:
        payload = safe_load(self.settings.model_registry_path.read_text(encoding="utf-8")) or {}
        registry = ModelRegistryDocument(**payload)
        for key, model in registry.models.items():
            if key != model.model_name:
                raise ValueError(f"Model registry key mismatch: {key} != {model.model_name}")
        if registry.default_model_name not in registry.models:
            raise ValueError(
                f"default_model_name is not registered: {registry.default_model_name}"
            )
        return registry

    def get_registered_model(self, model_name: str) -> RegisteredModel:
        registry = self.load_registry()
        try:
            return registry.models[model_name]
        except KeyError as exc:
            raise KeyError(f"Unknown model: {model_name}") from exc

    def save_registry(self, registry: ModelRegistryDocument) -> None:
        payload = registry.model_dump(mode="json")
        self.settings.model_registry_path.write_text(
            safe_dump(payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def upsert_model(self, model: RegisteredModel) -> str:
        registry = self.load_registry()
        action = "updated" if model.model_name in registry.models else "registered"
        registry.models[model.model_name] = model
        if registry.default_model_name not in registry.models:
            registry.default_model_name = model.model_name
        self.save_registry(registry)
        return action

    def delete_model(self, model_name: str, *, fallback_default_name: str | None = None) -> str:
        registry = self.load_registry()
        if model_name not in registry.models:
            raise KeyError(f"Unknown model: {model_name}")
        if len(registry.models) <= 1:
            raise ValueError("At least one model must remain registered.")

        del registry.models[model_name]
        if registry.default_model_name == model_name:
            if fallback_default_name and fallback_default_name in registry.models:
                registry.default_model_name = fallback_default_name
            else:
                registry.default_model_name = next(iter(registry.models))
        self.save_registry(registry)
        return registry.default_model_name

    def get_persisted_default_model_name(self) -> str | None:
        return self.persistence.get_app_setting(self.CURRENT_DEFAULT_MODEL_KEY)

    def set_persisted_default_model_name(self, model_name: str) -> None:
        self.persistence.set_app_setting(self.CURRENT_DEFAULT_MODEL_KEY, model_name)
