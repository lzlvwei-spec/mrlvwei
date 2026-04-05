from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from schemas.console import PromptDetail, PromptListResponse, PromptSaveRequest, PromptSaveResponse


router = APIRouter(prefix="/settings/prompts", tags=["settings"])


@router.get("", response_model=PromptListResponse)
async def list_prompts(request: Request) -> PromptListResponse:
    prompts = request.app.state.prompt_service.list_prompts()
    return PromptListResponse(prompts=prompts)


@router.get("/{prompt_name}", response_model=PromptDetail)
async def get_prompt(request: Request, prompt_name: str) -> PromptDetail:
    try:
        return request.app.state.prompt_service.get_prompt(prompt_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{prompt_name}", response_model=PromptSaveResponse)
async def save_prompt(
    request: Request,
    prompt_name: str,
    body: PromptSaveRequest,
) -> PromptSaveResponse:
    try:
        prompt = request.app.state.prompt_service.save_prompt(prompt_name, body.content)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return PromptSaveResponse(
        success=True,
        prompt=prompt,
        message=f"Prompt saved: {prompt.filename}",
    )
