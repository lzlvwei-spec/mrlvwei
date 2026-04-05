from __future__ import annotations

from datetime import datetime

from pydantic import Field

from schemas.common import FullTextProcessingStatus, RunMode, RunQualityLevel, RunStatus, StrictBaseModel


class PromptSummary(StrictBaseModel):
    prompt_name: str
    filename: str
    path: str
    modified_at: datetime
    restore_default_available: bool = False


class PromptDetail(PromptSummary):
    content: str


class PromptListResponse(StrictBaseModel):
    prompts: list[PromptSummary] = Field(default_factory=list)


class PromptSaveRequest(StrictBaseModel):
    content: str


class PromptSaveResponse(StrictBaseModel):
    success: bool
    prompt: PromptDetail
    message: str


class RunHistoryItem(StrictBaseModel):
    run_id: str
    novel_id: str
    display_title: str
    filename: str | None = None
    selected_model_name: str | None = None
    subgenre: str | None = None
    episode_count: int | None = None
    recommended_episode_count: int | None = None
    adaptation_fit_score: float | None = None
    hit_potential_score: float | None = None
    go_no_go: str | None = None
    status: RunStatus
    actual_model_called: bool = False
    full_text_processing_status: FullTextProcessingStatus = FullTextProcessingStatus.not_completed
    run_quality_level: RunQualityLevel = RunQualityLevel.preview_run
    quality_gate_passed: bool = True
    quality_gate_message: str | None = None
    current_stage: str | None = None
    run_mode: RunMode = RunMode.full
    created_at: datetime
    updated_at: datetime


class RunHistoryResponse(StrictBaseModel):
    runs: list[RunHistoryItem] = Field(default_factory=list)


class RunDeleteResponse(StrictBaseModel):
    success: bool
    deleted_run_id: str
    message: str
