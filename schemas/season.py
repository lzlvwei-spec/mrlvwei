from __future__ import annotations

from typing import Literal

from pydantic import Field

from schemas.adaptation import AdaptationStrategy, CharacterFunctionMap, RevenueBeatPlan
from schemas.business_rules import ResolvedBusinessRules
from schemas.common import StrictBaseModel
from schemas.control import CharacterBibleArtifact, FullTextReadinessReport, GlobalStoryControl, PlotTimelineArtifact


class EpisodeCard(StrictBaseModel):
    episode_no: int = Field(ge=1)
    objective: str
    conflict: str
    new_information: str
    emotional_shift: str
    payoff: str
    cliffhanger: str
    clip_potential: Literal["low", "medium", "high"]
    paywall_candidate: bool
    planning_flags: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class SeasonPlan(StrictBaseModel):
    season_title: str
    season_hook: str
    total_episodes: int = Field(ge=1)
    act_breaks: list[str] = Field(default_factory=list)
    escalation_curve: list[str] = Field(default_factory=list)


class EpisodePlannerInput(StrictBaseModel):
    adaptation_strategy: AdaptationStrategy
    character_function_map: CharacterFunctionMap
    revenue_beat_plan: RevenueBeatPlan
    resolved_rules: ResolvedBusinessRules
    global_story_control: GlobalStoryControl
    character_bible: CharacterBibleArtifact | None = None
    plot_timeline: PlotTimelineArtifact | None = None
    full_text_readiness_report: FullTextReadinessReport | None = None
    target_length: int = Field(default=100, ge=1, le=200)


class EpisodePlannerOutput(StrictBaseModel):
    season_plan: SeasonPlan
    episode_cards: list[EpisodeCard] = Field(default_factory=list, min_length=1)
    rule_trace: list[str] = Field(default_factory=list)
