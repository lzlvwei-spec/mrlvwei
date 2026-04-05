from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from config import Settings, get_settings


class LocalStorage:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_directories()

    def save_upload(self, novel_id: str, filename: str, content: bytes) -> Path:
        target_dir = self.settings.storage_dir / "novels" / novel_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / filename
        target_path.write_bytes(content)
        return target_path

    def save_json_artifact(self, run_id: str, artifact_name: str, payload: Any) -> Path:
        target_dir = self.settings.storage_dir / "artifacts" / run_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / artifact_name
        target_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target_path

    def save_text_artifact(self, run_id: str, artifact_name: str, content: str) -> Path:
        target_dir = self.settings.storage_dir / "artifacts" / run_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / artifact_name
        target_path.write_text(content, encoding="utf-8")
        return target_path

    @staticmethod
    def read_text(path: str | Path) -> str:
        return Path(path).read_text(encoding="utf-8")
