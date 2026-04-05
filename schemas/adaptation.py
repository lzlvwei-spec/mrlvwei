from __future__ import annotations

from typing import Literal

from pydantic import Field

from schemas.business_rules import ResolvedBusinessRules
from schemas.common import ALLOWED_EPISODE_COUNTS, StrictBaseModel
from schemas.control import CharacterBibleArtifact, FullTextReadinessReport, GlobalStoryControl, PlotTimelineArtifact
from schemas.evaluation import EpisodeCountCandidate, ProjectEvaluationOutput
from schemas.ip import IPDecompositionOutput
from schemas.novel import NovelManifest


class AdaptationStrategy(StrictBaseModel):
    project_logline: str
    target_audience: str
    short_drama_subgenre: str
    core_relationship_engine: str
    primary_emotional_loop: list[str] = Field(default_factory=list)
    must_keep_elements: list[str] = Field(default_factory=list)
    must_cut_elements: list[str] = Field(default_factory=list)
    merged_roles: list[str] = Field(default_factory=list)
    frontloaded_payoffs: list[str] = Field(default_factory=list)
    monetization_beats: list[str] = Field(default_factory=list)
    production_constraints: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class CorePremise(StrictBaseModel):
    logline: str
    promise_of_the_show: str
    opening_hook: str
    ending_payoff: str
    source_refs: list[str] = Field(default_factory=list)


class CharacterFunction(StrictBaseModel):
    character_name: str
    merged_from: list[str] = Field(default_factory=list)
    function_in_plot: str
    monetization_role: str
    chemistry_axis: str
    keep: bool = True
    source_refs: list[str] = Field(default_factory=list)


class CharacterFunctionMap(StrictBaseModel):
    items: list[CharacterFunction] = Field(default_factory=list, min_length=1)


class RevenueBeat(StrictBaseModel):
    beat_no: int = Field(ge=1)
    description: str
    intended_episode_range: str
    paywall_reason: str
    source_refs: list[str] = Field(default_factory=list)


class RevenueBeatPlan(StrictBaseModel):
    beats: list[RevenueBeat] = Field(default_factory=list, min_length=1)


class RiskItem(StrictBaseModel):
    risk: str
    severity: Literal["low", "medium", "high"]
    mitigation: str


class RiskRegister(StrictBaseModel):
    items: list[RiskItem] = Field(default_factory=list, min_length=1)


class EpisodeCountPlan(StrictBaseModel):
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


class ProjectEvaluationSummary(StrictBaseModel):
    go_no_go: Literal["go", "conditional_go", "no_go"]
    recommended_episode_count: int = Field(ge=min(ALLOWED_EPISODE_COUNTS), le=max(ALLOWED_EPISODE_COUNTS))
    episode_count_reasoning: list[str] = Field(default_factory=list, min_length=1)
    recommendation: str


class CommercialAdapterInput(StrictBaseModel):
    manifest: NovelManifest
    ip_output: IPDecompositionOutput
    resolved_rules: ResolvedBusinessRules
    project_evaluation: ProjectEvaluationOutput
    global_story_control: GlobalStoryControl
    character_bible: CharacterBibleArtifact | None = None
    plot_timeline: PlotTimelineArtifact | None = None
    full_text_readiness_report: FullTextReadinessReport | None = None


class CommercialAdapterOutput(StrictBaseModel):
    adaptation_strategy: AdaptationStrategy
    core_premise: CorePremise
    character_function_map: CharacterFunctionMap
    revenue_beat_plan: RevenueBeatPlan
    risk_register: RiskRegister
    episode_count_plan: EpisodeCountPlan
    project_evaluation_summary: ProjectEvaluationSummary
    rule_trace: list[str] = Field(default_factory=list)
