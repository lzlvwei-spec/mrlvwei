from __future__ import annotations

from pydantic import Field

from schemas.adaptation import AdaptationStrategy, CharacterFunctionMap
from schemas.business_rules import ResolvedBusinessRules
from schemas.common import StrictBaseModel
from schemas.control import (
    CharacterBibleArtifact,
    FullTextReadinessReport,
    GlobalStoryControl,
    PlotTimelineArtifact,
    ScriptBatchContext,
)
from schemas.season import EpisodeCard


class DialogueLine(StrictBaseModel):
    speaker: str
    text: str
    subtext: str | None = None


class SceneBlock(StrictBaseModel):
    scene_no: int = Field(ge=1)
    location: str
    time_of_day: str
    weather: str
    characters: list[str] = Field(default_factory=list, min_length=1)
    dramatic_purpose: str
    action: str
    dialogue: list[DialogueLine] = Field(default_factory=list, min_length=1)
    exit_hook: str | None = None


class StyleGuide(StrictBaseModel):
    tone: str
    dialogue_rules: list[str] = Field(default_factory=list)
    pacing_rules: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class EpisodeScript(StrictBaseModel):
    episode_no: int = Field(ge=1)
    title: str
    opening_hook: str
    scenes: list[SceneBlock] = Field(default_factory=list, min_length=1)
    closing_hook: str
    writing_flags: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class ScriptWriterInput(StrictBaseModel):
    episode_cards: list[EpisodeCard] = Field(default_factory=list, min_length=1)
    adaptation_strategy: AdaptationStrategy
    character_function_map: CharacterFunctionMap
    style_guide: StyleGuide
    resolved_rules: ResolvedBusinessRules
    global_story_control: GlobalStoryControl
    character_bible: CharacterBibleArtifact | None = None
    plot_timeline: PlotTimelineArtifact | None = None
    full_text_readiness_report: FullTextReadinessReport | None = None
    script_batch_context: ScriptBatchContext


class ScriptWriterOutput(StrictBaseModel):
    episode_scripts: list[EpisodeScript] = Field(default_factory=list, min_length=1)
    rule_trace: list[str] = Field(default_factory=list)
