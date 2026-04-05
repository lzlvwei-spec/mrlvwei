from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from schemas.common import RunStatus, TokenUsage, TraceRecord


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_trace_id() -> str:
    return f"trace_{uuid4().hex}"


def new_run_id() -> str:
    return f"run_{uuid4().hex}"


def new_novel_id() -> str:
    return f"novel_{uuid4().hex}"


def build_trace_record(
    *,
    trace_id: str,
    run_id: str,
    node_name: str,
    status: RunStatus,
    started_at: datetime,
    finished_at: datetime,
    duration_ms: int,
    model_id: str | None,
    selected_model_name: str | None,
    actual_model_called: bool,
    actual_model_id: str | None,
    generation_mode: str,
    prompt_version: str,
    retry_count: int,
    validation_ok: bool,
    token_usage: TokenUsage | None = None,
    fallback_occurred: bool = False,
    processing_scope: str = "unknown",
    full_text_processing_status: str = "not_completed",
    error_message: str | None = None,
) -> TraceRecord:
    return TraceRecord(
        trace_id=trace_id,
        run_id=run_id,
        node_name=node_name,
        status=status,
        started_at=started_at,
        finished_at=finished_at,
        duration_ms=duration_ms,
        model_id=model_id,
        selected_model_name=selected_model_name,
        actual_model_called=actual_model_called,
        actual_model_id=actual_model_id,
        generation_mode=generation_mode,
        prompt_version=prompt_version,
        retry_count=retry_count,
        validation_ok=validation_ok,
        token_usage=token_usage or TokenUsage(),
        fallback_occurred=fallback_occurred,
        processing_scope=processing_scope,
        full_text_processing_status=full_text_processing_status,
        error_message=error_message,
    )
