from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


ALLOWED_EPISODE_COUNTS = (40, 60, 80, 100)
RequestedTargetLength = int | Literal["auto"]


class StrictBaseModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
        use_enum_values=True,
    )


class PlanningMode(str, Enum):
    auto = "auto"
    manual = "manual"


class RunMode(str, Enum):
    full = "full"
    evaluate_only = "evaluate_only"
    preview_run = "preview_run"
    production_run = "production_run"


class RunQualityLevel(str, Enum):
    preview_run = "preview_run"
    production_run = "production_run"


class GenerationMode(str, Enum):
    heuristic = "heuristic"
    model = "model"
    model_fallback_to_heuristic = "model_fallback_to_heuristic"


class FullTextProcessingStatus(str, Enum):
    complete = "complete"
    partial = "partial"
    not_completed = "not_completed"


class NodeName(str, Enum):
    novel_ingest = "novel_ingest"
    ip_decomposer = "ip_decomposer"
    story_sanitizer = "story_sanitizer"
    project_evaluator = "project_evaluator"
    commercial_adapter = "commercial_adapter"
    episode_planner = "episode_planner"
    script_writer = "script_writer"
    qa_growth = "qa_growth"


class RunStatus(str, Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"


def normalize_requested_target_length(value: RequestedTargetLength | str | None) -> RequestedTargetLength | None:
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "auto":
            return "auto"
        if normalized.isdigit():
            value = int(normalized)
        else:
            raise ValueError("target_length must be auto or one of 40/60/80/100")
    if isinstance(value, int):
        if value not in ALLOWED_EPISODE_COUNTS:
            raise ValueError("target_length must be one of 40/60/80/100")
        return value
    raise ValueError("target_length must be auto or one of 40/60/80/100")


def resolve_planning_mode(
    target_length: RequestedTargetLength | str | None,
    planning_mode: PlanningMode | str | None,
) -> tuple[RequestedTargetLength, PlanningMode]:
    normalized_target = normalize_requested_target_length(target_length)
    if normalized_target is None:
        normalized_target = "auto"

    if planning_mode is None:
        resolved_mode = PlanningMode.auto if normalized_target == "auto" else PlanningMode.manual
    else:
        resolved_mode = PlanningMode(planning_mode)

    if resolved_mode == PlanningMode.manual and normalized_target == "auto":
        raise ValueError("planning_mode=manual requires target_length to be one of 40/60/80/100")

    return normalized_target, resolved_mode


def requested_run_quality_level(run_mode: RunMode | str) -> RunQualityLevel:
    return (
        RunQualityLevel.production_run
        if RunMode(run_mode) == RunMode.production_run
        else RunQualityLevel.preview_run
    )


class TokenUsage(StrictBaseModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class TraceRecord(StrictBaseModel):
    trace_id: str
    run_id: str
    node_name: str
    status: RunStatus
    started_at: datetime
    finished_at: datetime
    duration_ms: int = Field(ge=0)
    model_id: str | None = None
    selected_model_name: str | None = None
    actual_model_called: bool = False
    actual_model_id: str | None = None
    generation_mode: GenerationMode = GenerationMode.heuristic
    prompt_version: str
    retry_count: int = Field(default=0, ge=0)
    validation_ok: bool = True
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    fallback_occurred: bool = False
    processing_scope: str = "unknown"
    full_text_processing_status: FullTextProcessingStatus = FullTextProcessingStatus.not_completed
    error_message: str | None = None


class ArtifactSummary(StrictBaseModel):
    run_id: str
    node_name: str
    artifact_name: str
    artifact_format: str
    content_type: str
    created_at: datetime


class RunRecord(StrictBaseModel):
    run_id: str
    novel_id: str
    status: RunStatus
    trace_id: str
    target_length: int = Field(ge=1)
    requested_target_length: str = "auto"
    planning_mode: PlanningMode = PlanningMode.auto
    recommended_episode_count: int | None = Field(default=None, ge=1)
    run_mode: RunMode = RunMode.full
    generate_scripts: bool = True
    operator_notes: str | None = None
    selected_model_name: str | None = None
    actual_model_called: bool = False
    full_text_processing_status: FullTextProcessingStatus = FullTextProcessingStatus.not_completed
    run_quality_level: RunQualityLevel = RunQualityLevel.preview_run
    quality_gate_passed: bool = True
    quality_gate_message: str | None = None
    current_node: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class RunRequest(StrictBaseModel):
    novel_id: str
    target_length: RequestedTargetLength = "auto"
    planning_mode: PlanningMode | None = None
    generate_scripts: bool = True
    run_mode: RunMode = RunMode.full
    operator_notes: str | None = None

    @model_validator(mode="after")
    def validate_request(self) -> RunRequest:
        normalized_target, resolved_mode = resolve_planning_mode(self.target_length, self.planning_mode)
        object.__setattr__(self, "target_length", normalized_target)
        object.__setattr__(self, "planning_mode", resolved_mode)
        if self.run_mode == RunMode.evaluate_only:
            object.__setattr__(self, "generate_scripts", False)
        return self


class RerunRequest(StrictBaseModel):
    node_name: NodeName
    params: dict[str, Any] = Field(default_factory=dict)


class NovelUploadResponse(StrictBaseModel):
    novel_id: str
    filename: str
    stored_path: str


class OutputsIndexResponse(StrictBaseModel):
    run_id: str
    outputs: list[ArtifactSummary]


class ArtifactEnvelope(StrictBaseModel):
    run_id: str
    node_name: str
    artifact_name: str
    artifact_format: str
    content_type: str
    created_at: datetime
    content: Any


class RunSnapshotResponse(StrictBaseModel):
    run: RunRecord
    traces: list[TraceRecord]
    outputs: list[ArtifactSummary]
