from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from config import Settings, get_settings
from schemas.common import NodeName, StrictBaseModel
from services.openai_client import OpenAIResponsesClient
from services.prompt_service import PromptService


class BaseAgent(ABC):
    node_name: NodeName
    prompt_filename: str
    response_model: type[StrictBaseModel]

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.openai_client = OpenAIResponsesClient(self.settings)
        self.prompt_service = PromptService(self.settings)
        self.prompt_version = self.settings.prompt_version

    @property
    def model_id(self) -> str:
        return self.openai_client.get_model_for_node(self.node_name)

    @property
    def prompt_path(self) -> Path:
        return self.settings.prompt_dir / self.prompt_filename

    def load_prompt(self) -> str:
        return self.prompt_service.build_runtime_prompt(self.prompt_filename)

    @abstractmethod
    def run(self, payload: StrictBaseModel) -> StrictBaseModel:
        raise NotImplementedError
