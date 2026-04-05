from __future__ import annotations

from pathlib import Path

from config import Settings, get_settings
from schemas.console import PromptDetail, PromptSummary


class PromptService:
    SHARED_PROMPT_FILENAME = "_shared_constraints.md"
    MANAGED_PROMPTS = (
        SHARED_PROMPT_FILENAME,
        "novel_ingest.md",
        "ip_decomposer.md",
        "story_sanitizer.md",
        "project_evaluator.md",
        "commercial_adapter.md",
        "episode_planner.md",
        "script_writer.md",
        "qa_growth.md",
    )

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def list_prompts(self) -> list[PromptSummary]:
        prompts: list[PromptSummary] = []
        for filename in self.MANAGED_PROMPTS:
            path = self._resolve_prompt_path(filename)
            stats = path.stat()
            prompts.append(
                PromptSummary(
                    prompt_name=path.stem,
                    filename=filename,
                    path=str(path),
                    modified_at=stats.st_mtime_ns and self._ns_to_datetime(stats.st_mtime_ns),
                    restore_default_available=False,
                )
            )
        return prompts

    def get_prompt(self, prompt_name: str) -> PromptDetail:
        path = self._resolve_prompt_path(self._normalize_prompt_name(prompt_name))
        stats = path.stat()
        return PromptDetail(
            prompt_name=path.stem,
            filename=path.name,
            path=str(path),
            modified_at=self._ns_to_datetime(stats.st_mtime_ns),
            restore_default_available=False,
            content=path.read_text(encoding="utf-8"),
        )

    def build_runtime_prompt(self, prompt_name: str) -> str:
        filename = self._normalize_prompt_name(prompt_name)
        prompt_path = self._resolve_prompt_path(filename)
        prompt_text = prompt_path.read_text(encoding="utf-8")
        if filename == self.SHARED_PROMPT_FILENAME:
            return prompt_text

        shared_path = self._resolve_prompt_path(self.SHARED_PROMPT_FILENAME)
        shared_text = shared_path.read_text(encoding="utf-8").strip()
        prompt_text = prompt_text.strip()
        if not shared_text:
            return prompt_text
        if not prompt_text:
            return shared_text
        return f"{shared_text}\n\n{prompt_text}"

    def save_prompt(self, prompt_name: str, content: str) -> PromptDetail:
        path = self._resolve_prompt_path(self._normalize_prompt_name(prompt_name))
        path.write_text(content, encoding="utf-8")
        return self.get_prompt(path.stem)

    def _resolve_prompt_path(self, filename: str) -> Path:
        path = (self.settings.prompt_dir / filename).resolve()
        prompt_dir = self.settings.prompt_dir.resolve()
        if prompt_dir not in path.parents and path != prompt_dir:
            raise KeyError(f"Prompt is outside managed directory: {filename}")
        if not path.exists():
            raise KeyError(f"Prompt not found: {filename}")
        if path.name not in self.MANAGED_PROMPTS:
            raise KeyError(f"Prompt is not managed by console: {filename}")
        return path

    @staticmethod
    def _normalize_prompt_name(prompt_name: str) -> str:
        normalized = prompt_name.strip()
        if not normalized.endswith(".md"):
            normalized = f"{normalized}.md"
        return normalized

    @staticmethod
    def _ns_to_datetime(value: int):
        from datetime import datetime

        return datetime.fromtimestamp(value / 1_000_000_000)
