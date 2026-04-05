from __future__ import annotations

from typing import Literal

from pydantic import Field

from schemas.common import PlanningMode, RequestedTargetLength, StrictBaseModel


class GlobalSubgenreStrategy(StrictBaseModel):
    priority_order: list[str] = Field(default_factory=list, min_length=1)
    allow_hybrid_subgenre: bool = True
    max_primary_subgenres: int = Field(ge=1)
    max_secondary_subgenres: int = Field(ge=1)


class AudienceSegmentRule(StrictBaseModel):
    id: str
    description: str
    prefers: list[str] = Field(default_factory=list)


class SubgenreRule(StrictBaseModel):
    id: str
    market_heat: Literal["hot", "rising", "selective"]
    audience_fit: list[str] = Field(default_factory=list)
    premise_engines: list[str] = Field(default_factory=list)
    mandatory_elements: list[str] = Field(default_factory=list)
    frontload_payoffs: list[str] = Field(default_factory=list)
    avoid_patterns: list[str] = Field(default_factory=list)
    recommended_tags: list[str] = Field(default_factory=list)


class CoolingPatternRule(StrictBaseModel):
    id: str
    description: str
    rule: str


class SubgenreCatalog(StrictBaseModel):
    version: str
    default_market: str
    default_format: str
    global_strategy: GlobalSubgenreStrategy
    audience_segments: list[AudienceSegmentRule] = Field(default_factory=list, min_length=1)
    subgenres: list[SubgenreRule] = Field(default_factory=list, min_length=1)
    cooling_patterns: list[CoolingPatternRule] = Field(default_factory=list)


class PayoffRule(StrictBaseModel):
    id: str
    name: str
    weight: float = Field(ge=0.0, le=1.0)
    clip_value: Literal["low", "medium", "high"]
    earliest_episode: int = Field(ge=1)
    recommended_frequency_per_10_eps: int = Field(ge=0)


class HookRule(StrictBaseModel):
    id: str
    name: str
    strength: Literal["low", "medium", "high"]
    description: str


class OpeningPayoffRule(StrictBaseModel):
    min_count: int = Field(ge=0)
    allowed: list[str] = Field(default_factory=list)


class FrontloadRuleSet(StrictBaseModel):
    opening_window_eps: list[int] = Field(default_factory=list, min_length=2, max_length=2)
    required_opening_payoffs: OpeningPayoffRule
    first_major_reversal_window_eps: list[int] = Field(default_factory=list, min_length=2, max_length=2)
    first_major_reveal_window_eps: list[int] = Field(default_factory=list, min_length=2, max_length=2)


class PaywallHardRuleSet(StrictBaseModel):
    episode_before_paywall_must_create_urgent_question: bool
    episode_after_paywall_must_deliver_partial_resolution: bool
    max_fake_cliffhangers_per_10_eps: int = Field(ge=0)


class PaywallRuleSet(StrictBaseModel):
    first_paywall_window: list[int] = Field(default_factory=list, min_length=2, max_length=2)
    strong_paywall_windows: list[list[int]] = Field(default_factory=list)
    hard_rule: PaywallHardRuleSet


class AntiFatigueRuleSet(StrictBaseModel):
    no_same_payoff_more_than_twice_in_5_eps: bool
    no_same_hook_type_more_than_three_times_in_5_eps: bool
    if_three_eps_continuous_suffering: dict[str, bool] = Field(default_factory=dict)


class PayoffTaxonomy(StrictBaseModel):
    version: str
    payoff_types: list[PayoffRule] = Field(default_factory=list, min_length=1)
    hook_types: list[HookRule] = Field(default_factory=list, min_length=1)
    frontload_rules: FrontloadRuleSet
    paywall_rules: PaywallRuleSet
    anti_fatigue_rules: AntiFatigueRuleSet


class GlobalCharacterRules(StrictBaseModel):
    every_lead_must_have: list[str] = Field(default_factory=list)
    every_antagonist_must_have: list[str] = Field(default_factory=list)
    no_tool_only_characters: bool
    merge_redundant_support_roles: bool


class CharacterRoleDetail(StrictBaseModel):
    must_have: list[str] = Field(default_factory=list)
    commercial_functions: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    types: list[str] = Field(default_factory=list)


class RelationshipEngineRule(StrictBaseModel):
    id: str
    examples: list[str] = Field(default_factory=list)


class CharacterFunctionRule(StrictBaseModel):
    version: str
    global_character_rules: GlobalCharacterRules
    roles: dict[str, CharacterRoleDetail] = Field(default_factory=dict)
    relationship_engines: list[RelationshipEngineRule] = Field(default_factory=list)


class OpeningWindowRule(StrictBaseModel):
    must_include: list[str] = Field(default_factory=list, min_length=1)


class SeasonBlockRule(StrictBaseModel):
    name: str
    range: list[int] = Field(default_factory=list, min_length=2, max_length=2)
    goals: list[str] = Field(default_factory=list, min_length=1)


class DensityRuleSet(StrictBaseModel):
    min_mid_climax_per_5_eps: int | None = Field(default=None, ge=0)
    min_major_hook_per_10_eps: int | None = Field(default=None, ge=0)
    min_high_clip_eps_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    max_low_conflict_eps_streak: int | None = Field(default=None, ge=0)
    min_mid_climax_per_4_eps: int | None = Field(default=None, ge=0)
    min_major_hook_per_8_eps: int | None = Field(default=None, ge=0)


class SeasonTemplateRule(StrictBaseModel):
    target_episode_count: int = Field(ge=1)
    opening_rules: dict[str, OpeningWindowRule] = Field(default_factory=dict)
    blocks: list[SeasonBlockRule] = Field(default_factory=list)
    compress_from_100_ep: list[str] = Field(default_factory=list)
    density_rules: DensityRuleSet


class SeasonTemplateCatalog(StrictBaseModel):
    version: str
    default_template: str
    templates: dict[str, SeasonTemplateRule] = Field(default_factory=dict, min_length=1)


class DialogueRuleSet(StrictBaseModel):
    max_avg_chars_per_line: int = Field(ge=1)
    max_consecutive_exposition_lines: int = Field(ge=0)
    min_sharp_lines_per_episode: int = Field(ge=0)
    closing_line_should_hook: bool
    prefer: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)


class SceneRuleSet(StrictBaseModel):
    preferred_core_character_count: int = Field(ge=1)
    max_core_character_count: int = Field(ge=1)
    preferred_locations: list[str] = Field(default_factory=list)
    every_scene_must_have: list[str] = Field(default_factory=list)
    exit_hook_rate_target: float = Field(ge=0.0, le=1.0)


class ToneRule(StrictBaseModel):
    tone: list[str] = Field(default_factory=list)


class StyleGuideRule(StrictBaseModel):
    version: str
    dialogue_rules: DialogueRuleSet
    scene_rules: SceneRuleSet
    tone_by_subgenre: dict[str, ToneRule] = Field(default_factory=dict)


class AdaptationStrategyThreshold(StrictBaseModel):
    must_have_non_empty: list[str] = Field(default_factory=list)


class EpisodePlanThreshold(StrictBaseModel):
    min_episode_count: int = Field(ge=1)
    preferred_episode_count: int = Field(ge=1)
    require_paywall_candidates_in_first_30_eps: bool
    min_paywall_candidates_first_30_eps: int = Field(ge=0)
    min_high_clip_ratio: float = Field(ge=0.0, le=1.0)
    max_repeated_cliffhanger_pattern_ratio: float = Field(ge=0.0, le=1.0)


class ScriptThreshold(StrictBaseModel):
    require_first_3_eps_binding: bool
    require_first_5_eps_payoff: bool
    require_first_10_eps_major_reversal: bool
    max_avg_dialogue_length: int = Field(ge=1)
    min_sharp_lines_per_ep: int = Field(ge=0)
    min_scenes_per_ep: int = Field(ge=1)
    max_scenes_per_ep: int = Field(ge=1)


class QualityThresholdSet(StrictBaseModel):
    adaptation_strategy: AdaptationStrategyThreshold
    episode_plan: EpisodePlanThreshold
    scripts: ScriptThreshold
    red_flags: list[str] = Field(default_factory=list)


class QAThresholdRule(StrictBaseModel):
    version: str
    quality_thresholds: QualityThresholdSet


class ProjectEvaluationHardGateRule(StrictBaseModel):
    id: str
    label: str
    metric: str
    min_value: float | None = None
    max_value: float | None = None
    description: str


class ProjectEvaluationDimensionRule(StrictBaseModel):
    id: str
    label: str
    weight: int = Field(ge=1, le=100)


class ProjectEvaluationDecisionThreshold(StrictBaseModel):
    min_afs: float = Field(ge=0.0, le=100.0)
    min_hps: float = Field(ge=0.0, le=100.0)


class EpisodeCountBandRule(StrictBaseModel):
    episode_count: int = Field(ge=40, le=100)
    min_score: float = Field(ge=0.0, le=10.0)
    max_score: float = Field(ge=0.0, le=10.0)


class ProjectEvaluationRule(StrictBaseModel):
    version: str
    hard_gates: list[ProjectEvaluationHardGateRule] = Field(default_factory=list, min_length=1)
    afs_dimensions: list[ProjectEvaluationDimensionRule] = Field(default_factory=list, min_length=1)
    hps_dimensions: list[ProjectEvaluationDimensionRule] = Field(default_factory=list, min_length=1)
    decision_thresholds: dict[str, ProjectEvaluationDecisionThreshold] = Field(default_factory=dict, min_length=1)
    episode_count_bands: list[EpisodeCountBandRule] = Field(default_factory=list, min_length=1)


class BusinessRulesBundle(StrictBaseModel):
    subgenres: SubgenreCatalog
    payoff_taxonomy: PayoffTaxonomy
    character_functions: CharacterFunctionRule
    season_templates: SeasonTemplateCatalog
    style_guide: StyleGuideRule
    qa_thresholds: QAThresholdRule
    project_evaluation: ProjectEvaluationRule


class RulesResolutionInput(StrictBaseModel):
    target_length: int = Field(ge=1)
    requested_target_length: RequestedTargetLength = "auto"
    planning_mode: PlanningMode = PlanningMode.auto
    chosen_subgenre: str | None = None
    target_audience: str | None = None
    genre_candidates: list[str] = Field(default_factory=list)


class ResolvedBusinessRules(StrictBaseModel):
    target_length: int = Field(ge=1)
    requested_target_length: str
    planning_mode: PlanningMode
    effective_target_length: int = Field(ge=1)
    chosen_subgenre: str
    chosen_subgenre_source: Literal["explicit", "genre_candidate_match", "default"]
    target_audience: str
    target_audience_source: Literal["explicit", "subgenre_default", "bundle_default"]
    season_template_id: str
    default_market: str
    default_format: str
    genre_candidates_considered: list[str] = Field(default_factory=list)
    resolution_notes: list[str] = Field(default_factory=list)
    rules_version_map: dict[str, str] = Field(default_factory=dict)
    subgenre_rule: SubgenreRule
    target_audience_rule: AudienceSegmentRule | None = None
    season_template_rule: SeasonTemplateRule
    payoff_taxonomy: PayoffTaxonomy
    character_functions: CharacterFunctionRule
    style_guide: StyleGuideRule
    qa_thresholds: QAThresholdRule
    project_evaluation: ProjectEvaluationRule
