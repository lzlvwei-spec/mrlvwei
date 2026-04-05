from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from schemas.model_registry import (
    ConnectivityCheck,
    ModelCredentialResponse,
    ModelCredentialSaveRequest,
    ModelDeleteResponse,
    ModelConnectivityTestRequest,
    ModelConnectivityTestResponse,
    ModelListResponse,
    ModelRegisterRequest,
    ModelRegisterResponse,
    ModelSelectRequest,
    ModelSelectResponse,
)


router = APIRouter(prefix="/settings/models", tags=["settings"])


@router.get("", response_model=ModelListResponse)
async def list_models(request: Request) -> ModelListResponse:
    return request.app.state.model_resolver.list_models()


@router.post("/select", response_model=ModelSelectResponse)
async def select_model(request: Request, body: ModelSelectRequest) -> ModelSelectResponse:
    try:
        return request.app.state.model_resolver.select_default_model(body.model_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/register", response_model=ModelRegisterResponse)
async def register_model(request: Request, body: ModelRegisterRequest) -> ModelRegisterResponse:
    try:
        return request.app.state.model_resolver.register_model(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/credential", response_model=ModelCredentialResponse)
async def save_model_credential(
    request: Request,
    body: ModelCredentialSaveRequest,
) -> ModelCredentialResponse:
    try:
        return request.app.state.model_resolver.save_api_key_for_model(body.model_name, body.api_key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/test", response_model=ModelConnectivityTestResponse)
async def test_model_connectivity(
    request: Request,
    body: ModelConnectivityTestRequest,
) -> ModelConnectivityTestResponse:
    try:
        model = request.app.state.model_resolver.resolve_model(body.model_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    local_checks: list[ConnectivityCheck] = []
    try:
        request.app.state.model_resolver.list_models()
        local_checks.append(ConnectivityCheck(name="模型列表接口", success=True, detail="模型注册表读取正常。"))
    except Exception as exc:
        local_checks.append(ConnectivityCheck(name="模型列表接口", success=False, detail=str(exc)))

    try:
        request.app.state.prompt_service.list_prompts()
        local_checks.append(ConnectivityCheck(name="提示词接口", success=True, detail="提示词列表读取正常。"))
    except Exception as exc:
        local_checks.append(ConnectivityCheck(name="提示词接口", success=False, detail=str(exc)))

    try:
        request.app.state.persistence.list_runs(limit=5)
        local_checks.append(ConnectivityCheck(name="运行记录接口", success=True, detail="运行记录读取正常。"))
    except Exception as exc:
        local_checks.append(ConnectivityCheck(name="运行记录接口", success=False, detail=str(exc)))

    provider_result = request.app.state.openai_client.test_connection(model.model_name)
    provider_check = ConnectivityCheck(
        name="模型接口联通",
        success=bool(provider_result.get("success")),
        detail=str(provider_result.get("detail") or "未返回测试信息。"),
    )

    success = all(item.success for item in local_checks) and provider_check.success
    return ModelConnectivityTestResponse(
        success=success,
        tested_model_name=model.model_name,
        provider=model.provider,
        base_url=model.base_url,
        api_key_env_name=model.api_key_env_name,
        api_key_configured=request.app.state.model_resolver.is_api_key_configured(model),
        local_api_checks=local_checks,
        provider_api_check=provider_check,
        message="接口联通测试通过。" if success else "接口联通测试未通过，请查看下方明细。",
    )


@router.delete("/{model_name}/credential", response_model=ModelCredentialResponse)
async def delete_model_credential(request: Request, model_name: str) -> ModelCredentialResponse:
    try:
        return request.app.state.model_resolver.delete_api_key_for_model(model_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{model_name}", response_model=ModelDeleteResponse)
async def delete_model(request: Request, model_name: str) -> ModelDeleteResponse:
    try:
        return request.app.state.model_resolver.delete_model(model_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
