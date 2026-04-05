from __future__ import annotations

from typing import Literal

from pydantic import Field

from schemas.common import StrictBaseModel
from schemas.novel import ChapterList, NovelManifest


class CharacterCard(StrictBaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)
    role_type: Literal["lead", "support", "antagonist", "utility"]
    public_identity: str
    hidden_identity: str | None = None
    core_desire: str
    core_wound: str | None = None
    leverage_points: list[str] = Field(default_factory=list)
    commercial_function: list[str] = Field(default_factory=list)
    relationship_notes: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class CharacterRoster(StrictBaseModel):
    characters: list[CharacterCard] = Field(default_factory=list, min_length=1)


class RelationshipEdge(StrictBaseModel):
    from_character: str
    to_character: str
    relation_type: str
    intensity: int = Field(default=5, ge=1, le=10)
    notes: str
    source_refs: list[str] = Field(default_factory=list)


class RelationshipGraph(StrictBaseModel):
    edges: list[RelationshipEdge] = Field(default_factory=list)


class StoryEvent(StrictBaseModel):
    event_id: str
    chapter_refs: list[str] = Field(default_factory=list, min_length=1)
    title: str
    event_type: str
    actors: list[str] = Field(default_factory=list, min_length=1)
    summary: str
    conflict_value: int = Field(ge=1, le=10)
    payoff_value: int = Field(ge=1, le=10)
    visualizable: bool
    hook_candidate: bool


class EventTable(StrictBaseModel):
    events: list[StoryEvent] = Field(default_factory=list, min_length=1)


class HookItem(StrictBaseModel):
    hook_id: str
    label: str
    trigger: str
    expected_payoff: str
    source_refs: list[str] = Field(default_factory=list)


class HookTable(StrictBaseModel):
    hooks: list[HookItem] = Field(default_factory=list)


class PayoffItem(StrictBaseModel):
    payoff_id: str
    label: str
    setup: str
    payoff: str
    source_refs: list[str] = Field(default_factory=list)


class PayoffTable(StrictBaseModel):
    payoffs: list[PayoffItem] = Field(default_factory=list)


class CutItem(StrictBaseModel):
    branch_name: str
    reason: str
    impact: str
    source_refs: list[str] = Field(default_factory=list)


class CutList(StrictBaseModel):
    cuts: list[CutItem] = Field(default_factory=list)


class IPChunkExtraction(StrictBaseModel):
    chunk_id: str
    chunk_label: str
    start_chapter_no: int = Field(ge=1)
    end_chapter_no: int = Field(ge=1)
    chapter_refs: list[str] = Field(default_factory=list, min_length=1)
    major_characters: list[str] = Field(default_factory=list)
    new_characters: list[str] = Field(default_factory=list)
    key_events: list[str] = Field(default_factory=list)
    relationship_changes: list[str] = Field(default_factory=list)
    evidence_chapters: list[str] = Field(default_factory=list, min_length=1)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    hook_candidates: list[str] = Field(default_factory=list)
    payoff_candidates: list[str] = Field(default_factory=list)
    cut_candidates: list[str] = Field(default_factory=list)
    scope_summary: str


class IPDecompositionInput(StrictBaseModel):
    manifest: NovelManifest
    chapter_list: ChapterList


class IPDecompositionOutput(StrictBaseModel):
    character_roster: CharacterRoster
    relationship_graph: RelationshipGraph
    event_table: EventTable
    hook_table: HookTable
    payoff_table: PayoffTable
    cut_list: CutList
    chunk_count: int = Field(default=0, ge=0)
    covered_chapter_count: int = Field(default=0, ge=0)
    total_chapter_count: int = Field(default=0, ge=0)
    covered_chapter_range: str = ""
    full_text_coverage_complete: bool = False
    global_merge_stable: bool = False
    rule_trace: list[str] = Field(default_factory=list)
