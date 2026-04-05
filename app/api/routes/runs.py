from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request

from schemas.common import NodeName, RerunRequest, RunRequest, RunSnapshotResponse
from schemas.console import RunDeleteResponse, RunHistoryItem, RunHistoryResponse


router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("/history", response_model=RunHistoryResponse)
async def list_run_history(request: Request) -> RunHistoryResponse:
    runs = request.app.state.persistence.list_runs()
    items: list[RunHistoryItem] = []
    for run in runs:
        novel_row = request.app.state.persistence.get_novel_row(run.novel_id)
        manifest_payload = {}
        if novel_row and novel_row["manifest_json"]:
            manifest_payload = json.loads(novel_row["manifest_json"])
        display_title = (
            manifest_payload.get("title")
            or (novel_row["original_filename"] if novel_row else None)
            or run.novel_id
        )
        filename = novel_row["original_filename"] if novel_row else None
        project_evaluator = _safe_get_artifact_content(request, run.run_id, "project_evaluator.json")
        commercial_adapter = _safe_get_artifact_content(request, run.run_id, "commercial_adapter.json")
        traces = request.app.state.persistence.list_traces(run.run_id)
        current_stage = run.current_node or (traces[-1].node_name if traces else None)
        items.append(
            RunHistoryItem(
                run_id=run.run_id,
                novel_id=run.novel_id,
                display_title=display_title,
                filename=filename,
                selected_model_name=run.selected_model_name or (traces[-1].selected_model_name if traces else None),
                subgenre=(
                    (project_evaluator or {}).get("recommended_subgenre")
                    or ((commercial_adapter or {}).get("adaptation_strategy") or {}).get("short_drama_subgenre")
                ),
                episode_count=run.target_length,
                recommended_episode_count=run.recommended_episode_count,
                adaptation_fit_score=(project_evaluator or {}).get("adaptation_fit_score"),
                hit_potential_score=(project_evaluator or {}).get("hit_potential_score"),
                go_no_go=(project_evaluator or {}).get("go_no_go"),
                status=run.status,
                actual_model_called=run.actual_model_called,
                full_text_processing_status=run.full_text_processing_status,
                run_quality_level=run.run_quality_level,
                quality_gate_passed=run.quality_gate_passed,
                quality_gate_message=run.quality_gate_message,
                current_stage=current_stage,
                run_mode=run.run_mode,
                created_at=run.created_at,
                updated_at=run.updated_at,
            )
        )
    return RunHistoryResponse(runs=items)


@router.post("", response_model=RunSnapshotResponse)
async def create_run(request: Request, body: RunRequest) -> RunSnapshotResponse:
    novel_paths = request.app.state.persistence.get_novel_source_paths(body.novel_id)
    if not novel_paths:
        raise HTTPException(status_code=404, detail=f"Novel not found: {body.novel_id}")
    snapshot = request.app.state.orchestrator.start_run(
        novel_id=body.novel_id,
        target_length=body.target_length,
        planning_mode=body.planning_mode,
        generate_scripts=body.generate_scripts,
        run_mode=body.run_mode,
        operator_notes=body.operator_notes,
    )
    return RunSnapshotResponse(**snapshot)


@router.get("/{run_id}", response_model=RunSnapshotResponse)
async def get_run(request: Request, run_id: str) -> RunSnapshotResponse:
    try:
        snapshot = request.app.state.orchestrator.get_run_snapshot(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return RunSnapshotResponse(**snapshot)


@router.post("/{run_id}/rerun", response_model=RunSnapshotResponse)
async def rerun_node(request: Request, run_id: str, body: RerunRequest) -> RunSnapshotResponse:
    try:
        snapshot = request.app.state.orchestrator.rerun_node(
            run_id=run_id,
            node_name=NodeName(body.node_name),
            params=body.params,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception:
        snapshot = request.app.state.orchestrator.get_run_snapshot(run_id)
    return RunSnapshotResponse(**snapshot)


@router.delete("/{run_id}", response_model=RunDeleteResponse)
async def delete_run(request: Request, run_id: str) -> RunDeleteResponse:
    try:
        request.app.state.persistence.delete_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return RunDeleteResponse(
        success=True,
        deleted_run_id=run_id,
        message=f"已删除运行记录：{run_id}",
    )


def _safe_get_artifact_content(request: Request, run_id: str, artifact_name: str):
    try:
        return request.app.state.persistence.get_artifact(run_id, artifact_name).content
    except KeyError:
        return None
