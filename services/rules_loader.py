from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from config import Settings, get_settings
from schemas.business_rules import (
    BusinessRulesBundle,
    CharacterFunctionRule,
    PayoffTaxonomy,
    ProjectEvaluationRule,
    QAThresholdRule,
    SeasonTemplateCatalog,
    StyleGuideRule,
    SubgenreCatalog,
)


class RulesLoader:
    FILE_TO_MODEL = {
        "subgenres.yaml": ("subgenres", SubgenreCatalog),
        "payoff_taxonomy.yaml": ("payoff_taxonomy", PayoffTaxonomy),
        "character_functions.yaml": ("character_functions", CharacterFunctionRule),
        "season_templates.yaml": ("season_templates", SeasonTemplateCatalog),
        "style_guide_short_drama.yaml": ("style_guide", StyleGuideRule),
        "qa_thresholds.yaml": ("qa_thresholds", QAThresholdRule),
        "project_evaluation.yaml": ("project_evaluation", ProjectEvaluationRule),
    }

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.rules_dir = Path(self.settings.business_rules_dir)

    def load_bundle(self) -> BusinessRulesBundle:
        payload: dict[str, Any] = {}
        for filename, (bundle_key, model) in self.FILE_TO_MODEL.items():
            payload[bundle_key] = self._load_file(filename, model)
        return BusinessRulesBundle(**payload)

    def _load_file(self, filename: str, model: type[Any]) -> Any:
        path = self.rules_dir / filename
        if not path.exists():
            raise FileNotFoundError(f"Business rules file not found: {path}")
        raw_text = path.read_text(encoding="utf-8")
        loaded = yaml.safe_load(raw_text)
        if not isinstance(loaded, dict):
            raise ValueError(f"Business rules file must parse to a mapping: {path}")
        return model(**loaded)
