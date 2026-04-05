from __future__ import annotations

from typing import Literal

from pydantic import Field

from schemas.business_rules import ResolvedBusinessRules
from schemas.common import ALLOWED_EPISODE_COUNTS, StrictBaseModel
from schemas.control import CharacterBibleArtifact, FullTextReadinessReport, GlobalStoryControl, PlotTimelineArtifact
from schemas.ip import IPDecompositionOutput
from schemas.novel import ChapterList, NovelManifest


class EpisodeCountCandidate(StrictBaseModel):
    episode_count: int = Field(ge=min(ALLOWED_EPISODE_COUNTS), le=max(ALLOWED_EPISODE_COUNTS))
    fit_score: float = Field(ge=0.0, le=10.0)
    reason: str


class HardGateCheckResult(StrictBaseModel):
    gate_id: str
    label: str
    metric: str
    passed: bool
    actual_value: float
    min_value: float | None = None
    max_value: float | None = None
    description: str


class HardGateResult(StrictBaseModel):
    passed: bool
    checks: list[HardGateCheckResult] = Field(default_factory=list, min_length=1)
    failed_gate_ids: list[str] = Field(default_factory=list)


class ScoreDimensionResult(StrictBaseModel):
    dimension_id: str
    label: str
    weight: int = Field(ge=1, le=100)
    raw_score: float = Field(ge=0.0, le=10.0)
    weighted_score: float = Field(ge=0.0, le=100.0)
    reason: str


class ProjectEvaluationInput(StrictBaseModel):
    manifest: NovelManifest
    chapter_list: ChapterList
    ip_output: IPDecompositionOutput
    resolved_rules: ResolvedBusinessRules
    global_story_control: GlobalStoryControl | None = None
    character_bible: CharacterBibleArtifact | None = None
    plot_timeline: PlotTimelineArtifact | None = None
    full_text_readiness_report: FullTextReadinessReport | None = None


class ProjectEvaluationOutput(StrictBaseModel):
    hard_gate_result: HardGateResult
    adaptation_fit_score: float = Field(ge=0.0, le=100.0)
    hit_potential_score: float = Field(ge=0.0, le=100.0)
    recommendation: str
    recommended_subgenre: str
    recommended_episode_count: int = Field(ge=min(ALLOWED_EPISODE_COUNTS), le=max(ALLOWED_EPISODE_COUNTS))
    episode_count_candidates: list[EpisodeCountCandidate] = Field(default_factory=list, min_length=1)
    episode_count_reasoning: list[str] = Field(default_factory=list, min_length=1)
    story_scope_score: float = Field(ge=0.0, le=10.0)
    payoff_density_score: float = Field(ge=0.0, le=10.0)
    complexity_score: float = Field(ge=0.0, le=10.0)
    sustainable_hook_score: float = Field(ge=0.0, le=10.0)
    mainline_count: int = Field(ge=1)
    sideline_count: int = Field(ge=0)
    high_value_event_count: int = Field(ge=0)
    padding_risk_score: float = Field(ge=0.0, le=10.0)
    strengths: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    go_no_go: Literal["go", "conditional_go", "no_go"]
    afs_breakdown: list[ScoreDimensionResult] = Field(default_factory=list, min_length=1)
    hps_breakdown: list[ScoreDimensionResult] = Field(default_factory=list, min_length=1)
    rule_trace: list[str] = Field(default_factory=list)
