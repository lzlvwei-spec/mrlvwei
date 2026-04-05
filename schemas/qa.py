from __future__ import annotations

from pydantic import Field

from schemas.adaptation import AdaptationStrategy
from schemas.business_rules import ResolvedBusinessRules
from schemas.common import StrictBaseModel
from schemas.script import EpisodeScript
from schemas.season import EpisodeCard, SeasonPlan


class QualityReport(StrictBaseModel):
    overall_score: float = Field(ge=0.0, le=10.0)
    pacing_score: float = Field(ge=0.0, le=10.0)
    hook_density_score: float = Field(ge=0.0, le=10.0)
    character_consistency_score: float = Field(ge=0.0, le=10.0)
    monetization_readiness_score: float = Field(ge=0.0, le=10.0)
    issues: list[str] = Field(default_factory=list)
    fixes: list[str] = Field(default_factory=list)


class EpisodeScore(StrictBaseModel):
    episode_no: int = Field(ge=1)
    score: float = Field(ge=0.0, le=10.0)
    reason: str


class GrowthPackage(StrictBaseModel):
    cover_titles: list[str] = Field(default_factory=list, min_length=1)
    clip_points: list[str] = Field(default_factory=list, min_length=1)
    tags: list[str] = Field(default_factory=list, min_length=1)
    standout_moments: list[str] = Field(default_factory=list, min_length=1)
    recommended_episodes: list[int] = Field(default_factory=list, min_length=1)


class RevisionItem(StrictBaseModel):
    priority: int = Field(ge=1, le=3)
    issue: str
    fix_direction: str


class RevisionPlan(StrictBaseModel):
    items: list[RevisionItem] = Field(default_factory=list)


class QAGrowthInput(StrictBaseModel):
    season_plan: SeasonPlan
    episode_cards: list[EpisodeCard] = Field(default_factory=list, min_length=1)
    episode_scripts: list[EpisodeScript] = Field(default_factory=list, min_length=1)
    adaptation_strategy: AdaptationStrategy
    resolved_rules: ResolvedBusinessRules


class QAGrowthOutput(StrictBaseModel):
    quality_report: QualityReport
    growth_package: GrowthPackage
    revision_plan: RevisionPlan
    episode_scores: list[EpisodeScore] = Field(default_factory=list, min_length=1)
    rule_trace: list[str] = Field(default_factory=list)
