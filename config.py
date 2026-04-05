from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    app_name: str = "drama-agent-factory"
    env: str = "dev"
    db_path: Path = ROOT_DIR / "data" / "drama_agent_factory.db"
    storage_dir: Path = ROOT_DIR / "data" / "storage"
    prompt_dir: Path = ROOT_DIR / "prompts"
    business_rules_dir: Path = ROOT_DIR / "business_rules"
    sample_data_dir: Path = ROOT_DIR / "data" / "samples"
    model_registry_path: Path = ROOT_DIR / "model_registry.yaml"
    enable_windows_env_lookup: bool = True

    prompt_version: str = "v0"
    deterministic_mode: bool = True
    max_retries: int = 2
    default_target_length: int = 100
    generate_script_count: int = 10

    orchestrator_model: str = "gpt-5.4"
    novel_ingest_model: str = "gpt-5.4-mini"
    ip_decomposer_model: str = "gpt-5.4"
    project_evaluator_model: str = "gpt-5.4-mini"
    commercial_adapter_model: str = "gpt-5.4"
    episode_planner_model: str = "gpt-5.4"
    script_writer_model: str = "gpt-5.4"
    qa_growth_model: str = "gpt-5.4-mini"

    ip_decomposer_generation_mode: Literal["heuristic", "model"] = "model"
    ip_decomposer_model_retries: int = 1
    ip_decomposer_model_fallback_to_heuristic: bool = True
    project_evaluator_generation_mode: Literal["heuristic", "model"] = "model"
    project_evaluator_model_retries: int = 1
    project_evaluator_model_fallback_to_heuristic: bool = True
    story_sanitizer_generation_mode: Literal["heuristic", "model"] = "model"
    story_sanitizer_model_retries: int = 1
    story_sanitizer_model_fallback_to_heuristic: bool = True
    commercial_adapter_generation_mode: Literal["heuristic", "model"] = "model"
    commercial_adapter_model_retries: int = 1
    commercial_adapter_model_fallback_to_heuristic: bool = True
    episode_planner_generation_mode: Literal["heuristic", "model"] = "model"
    episode_planner_model_retries: int = 1
    episode_planner_model_fallback_to_heuristic: bool = True
    script_writer_generation_mode: Literal["heuristic", "model"] = "model"
    script_writer_model_retries: int = 1
    script_writer_model_fallback_to_heuristic: bool = True
    qa_growth_generation_mode: Literal["heuristic", "model"] = "model"
    qa_growth_model_retries: int = 1
    qa_growth_model_fallback_to_heuristic: bool = True
    default_model_name: str | None = None

    openai_api_key: str | None = None
    deepseek_api_key: str | None = None
    ark_api_key: str | None = None
    anthropic_api_key: str | None = None
    openai_base_url: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="DAF_",
        extra="ignore",
    )

    def ensure_directories(self) -> None:
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.storage_dir.joinpath("novels").mkdir(parents=True, exist_ok=True)
        self.storage_dir.joinpath("artifacts").mkdir(parents=True, exist_ok=True)
        self.storage_dir.joinpath("exports").mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def lookup_api_key(self, env_name: str) -> str | None:
        env_name = env_name.strip()
        mapped_values = {
            "DAF_OPENAI_API_KEY": self.openai_api_key,
            "DAF_DEEPSEEK_API_KEY": self.deepseek_api_key,
            "DAF_ARK_API_KEY": self.ark_api_key,
            "DAF_ANTHROPIC_API_KEY": self.anthropic_api_key,
        }
        value = mapped_values.get(env_name) or os.getenv(env_name)
        if value:
            return value
        if not self.enable_windows_env_lookup:
            return None
        return self._lookup_windows_env_var(env_name)

    @staticmethod
    def _lookup_windows_env_var(env_name: str) -> str | None:
        if os.name != "nt":
            return None
        try:
            import winreg
        except ImportError:
            return None

        locations = [
            (winreg.HKEY_CURRENT_USER, "Environment"),
            (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        ]
        for hive, subkey in locations:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, env_name)
                    if value:
                        return str(value)
            except OSError:
                continue
        return None


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
