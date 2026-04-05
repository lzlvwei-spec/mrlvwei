from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from schemas.common import ArtifactEnvelope, OutputsIndexResponse
from schemas.presentation import ReadableArtifactEnvelope


router = APIRouter(prefix="/runs/{run_id}/outputs", tags=["outputs"])


@router.get("", response_model=OutputsIndexResponse)
async def list_outputs(request: Request, run_id: str) -> OutputsIndexResponse:
    outputs = request.app.state.persistence.list_artifacts(run_id)
    return OutputsIndexResponse(run_id=run_id, outputs=outputs)


@router.get("/{artifact_name}", response_model=ArtifactEnvelope)
async def get_output(request: Request, run_id: str, artifact_name: str) -> ArtifactEnvelope:
    try:
        return request.app.state.persistence.get_artifact(run_id, artifact_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{artifact_name}/readable", response_model=ReadableArtifactEnvelope)
async def get_readable_output(request: Request, run_id: str, artifact_name: str) -> ReadableArtifactEnvelope:
    try:
        return request.app.state.artifact_presenter.get_readable_artifact(run_id, artifact_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{artifact_name}/download")
async def download_output(
    request: Request,
    run_id: str,
    artifact_name: str,
    format: str = Query(default="md", pattern="^(docx|md|txt)$"),
) -> FileResponse:
    try:
        path, filename, media_type = request.app.state.artifact_presenter.export_artifact(
            run_id,
            artifact_name,
            format,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return FileResponse(path, media_type=media_type, filename=filename)
