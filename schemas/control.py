from __future__ import annotations

from typing import Literal

from pydantic import Field

from schemas.common import StrictBaseModel


class StoryMapBeat(StrictBaseModel):
    beat_id: str
    label: str
    stage: str
    beat_type: Literal["mainline", "sideline", "relationship", "secret", "payoff"]
    summary: str
    function_in_pipeline: str
    linked_characters: list[str] = Field(default_factory=list)
    recommended_episode_window: str
    chapter_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class CharacterBibleEntry(StrictBaseModel):
    character_name: str
    role_type: Literal["lead", "support", "antagonist", "utility"]
    public_identity: str
    hidden_identity: str | None = None
    core_desire: str
    core_wound: str | None = None
    stable_traits: list[str] = Field(default_factory=list)
    relationship_axes: list[str] = Field(default_factory=list)
    do_not_break_rules: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class SecretRevealEntry(StrictBaseModel):
    secret_id: str
    secret_summary: str
    current_holders: list[str] = Field(default_factory=list)
    hidden_from: list[str] = Field(default_factory=list)
    reveal_priority: Literal["early", "mid", "late"]
    reveal_window_hint: str
    trigger_hint: str
    chapter_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class ChapterChunkRef(StrictBaseModel):
    chunk_id: str
    chunk_label: str
    start_chapter_no: int = Field(ge=1)
    end_chapter_no: int = Field(ge=1)
    chapter_ids: list[str] = Field(default_factory=list, min_length=1)
    chapter_refs: list[str] = Field(default_factory=list, min_length=1)
    summary: str


class ChapterChunkIndex(StrictBaseModel):
    chunks: list[ChapterChunkRef] = Field(default_factory=list, min_length=1)


class ChapterEvidenceItem(StrictBaseModel):
    evidence_id: str
    evidence_type: Literal["event", "relationship", "secret", "payoff", "hook"]
    summary: str
    chapter_refs: list[str] = Field(default_factory=list, min_length=1)
    source_refs: list[str] = Field(default_factory=list, min_length=1)


class ChunkExtractionOutput(StrictBaseModel):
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
    scope_summary: str
    story_beats: list[str] = Field(default_factory=list)
    relationship_updates: list[str] = Field(default_factory=list)
    secret_updates: list[str] = Field(default_factory=list)
    payoff_updates: list[str] = Field(default_factory=list)
    carry_forward_questions: list[str] = Field(default_factory=list)
    evidence_items: list[ChapterEvidenceItem] = Field(default_factory=list)


class ChunkExtractionBundle(StrictBaseModel):
    extractions: list[ChunkExtractionOutput] = Field(default_factory=list, min_length=1)


class GlobalStoryControl(StrictBaseModel):
    novel_id: str
    title: str
    control_stage: Literal["initial", "merged", "sanitized"]
    overview: str
    main_conflicts: list[str] = Field(default_factory=list)
    must_keep_candidates: list[str] = Field(default_factory=list)
    global_story_map: list[StoryMapBeat] = Field(default_factory=list)
    character_bible: list[CharacterBibleEntry] = Field(default_factory=list)
    secret_reveal_table: list[SecretRevealEntry] = Field(default_factory=list)
    must_remember_rules: list[str] = Field(default_factory=list)
    chapter_chunk_ids: list[str] = Field(default_factory=list)
    total_chapters: int = Field(default=0, ge=0)
    covered_chapter_count: int = Field(default=0, ge=0)
    covered_chapter_range: str = ""
    total_chunks: int = Field(default=0, ge=0)
    covered_chunk_count: int = Field(default=0, ge=0)
    full_text_coverage_complete: bool = False
    global_merge_stable: bool = False
    source_refs: list[str] = Field(default_factory=list)
    uncertainty_notes: list[str] = Field(default_factory=list)


class CharacterBibleArtifact(StrictBaseModel):
    novel_id: str
    title: str
    full_text_coverage_complete: bool = False
    global_merge_stable: bool = False
    covered_chapter_range: str = ""
    total_characters: int = Field(default=0, ge=0)
    characters: list[CharacterBibleEntry] = Field(default_factory=list)


class PlotTimelineEntry(StrictBaseModel):
    sequence_no: int = Field(ge=1)
    title: str
    event_type: str
    summary: str
    actors: list[str] = Field(default_factory=list)
    chapter_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class PlotTimelineArtifact(StrictBaseModel):
    novel_id: str
    title: str
    full_text_coverage_complete: bool = False
    global_merge_stable: bool = False
    covered_chapter_range: str = ""
    total_events: int = Field(default=0, ge=0)
    timeline: list[PlotTimelineEntry] = Field(default_factory=list)


class FullTextReadinessReport(StrictBaseModel):
    novel_id: str
    title: str
    total_chapters: int = Field(default=0, ge=0)
    covered_chapter_count: int = Field(default=0, ge=0)
    covered_chapter_range: str = ""
    total_chunks: int = Field(default=0, ge=0)
    extracted_chunk_count: int = Field(default=0, ge=0)
    missing_chunk_ids: list[str] = Field(default_factory=list)
    uncovered_chapter_ids: list[str] = Field(default_factory=list)
    low_confidence_chunk_ids: list[str] = Field(default_factory=list)
    major_character_count: int = Field(default=0, ge=0)
    high_value_event_count: int = Field(default=0, ge=0)
    full_text_coverage_complete: bool = False
    global_merge_stable: bool = False
    gate_passed: bool = False
    gate_issues: list[str] = Field(default_factory=list)
    recommendation: str = ""


class RevealPlanEntry(StrictBaseModel):
    reveal_id: str
    reveal_type: Literal["secret", "identity", "relationship", "reversal"]
    reveal_label: str
    reveal_summary: str
    reveal_priority: Literal["early", "mid", "late"]
    stage_hint: str
    trigger_hint: str
    payoff_goal: str
    chapter_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class RevealPlanArtifact(StrictBaseModel):
    novel_id: str
    title: str
    total_reveals: int = Field(default=0, ge=0)
    reveals: list[RevealPlanEntry] = Field(default_factory=list)


class StorySanitizerInput(StrictBaseModel):
    global_story_control: GlobalStoryControl
    character_bible: CharacterBibleArtifact
    plot_timeline: PlotTimelineArtifact
    full_text_readiness_report: FullTextReadinessReport


class StorySanitizerOutput(StrictBaseModel):
    sanitized_story_control: GlobalStoryControl
    sanitized_character_bible: CharacterBibleArtifact
    sanitized_plot_timeline: PlotTimelineArtifact
    reveal_plan: RevealPlanArtifact
    cleaned_text_count: int = Field(default=0, ge=0)
    sanitizer_gate_passed: bool = False
    residual_issues: list[str] = Field(default_factory=list)
    rule_trace: list[str] = Field(default_factory=list)


class BatchContinuitySummary(StrictBaseModel):
    batch_id: str
    episode_range: str
    continuity_summary: str
    carry_forward_relationships: list[str] = Field(default_factory=list)
    carry_forward_secrets: list[str] = Field(default_factory=list)
    unresolved_threads: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)


class ScriptBatchContext(StrictBaseModel):
    batch_id: str
    episode_start: int = Field(ge=1)
    episode_end: int = Field(ge=1)
    global_story_map: list[StoryMapBeat] = Field(default_factory=list)
    character_bible: list[CharacterBibleEntry] = Field(default_factory=list)
    secret_reveal_table: list[SecretRevealEntry] = Field(default_factory=list)
    previous_batch_continuity: BatchContinuitySummary
    current_batch_chapter_evidence: list[ChapterEvidenceItem] = Field(default_factory=list)
    current_batch_focus: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
