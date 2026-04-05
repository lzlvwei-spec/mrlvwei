from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator

from schemas.common import StrictBaseModel


class RegisteredModel(StrictBaseModel):
    model_name: str
    provider: Literal["deepseek", "volcengine", "openai", "anthropic"]
    base_url: str
    api_key_env_name: str
    supports_structured_output: bool
    supports_reasoning: bool
    is_enabled: bool = True

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("base_url 必须是 http 或 https 地址。")
        return value

    @field_validator("api_key_env_name")
    @classmethod
    def validate_api_key_env_name(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", value):
            raise ValueError("api_key_env_name 必须填写环境变量名，不能直接填写真实 API key。")
        return value


class ModelRegistryDocument(StrictBaseModel):
    version: str
    default_model_name: str
    models: dict[str, RegisteredModel] = Field(default_factory=dict, min_length=1)


class RuntimeModelSummary(RegisteredModel):
    api_key_configured: bool = False
    is_current_default: bool = False


class ModelListResponse(StrictBaseModel):
    current_default_model_name: str
    models: list[RuntimeModelSummary] = Field(default_factory=list)


class ModelSelectRequest(StrictBaseModel):
    model_name: str


class ModelSelectResponse(StrictBaseModel):
    success: bool
    current_default_model_name: str
    selected_model: RuntimeModelSummary
    message: str


class ModelRegisterRequest(RegisteredModel):
    pass


class ModelRegisterResponse(StrictBaseModel):
    success: bool
    current_default_model_name: str
    model: RuntimeModelSummary
    message: str


class ModelDeleteResponse(StrictBaseModel):
    success: bool
    current_default_model_name: str
    deleted_model_name: str
    message: str


class ConnectivityCheck(StrictBaseModel):
    name: str
    success: bool
    detail: str


class ModelConnectivityTestRequest(StrictBaseModel):
    model_name: str | None = None


class ModelConnectivityTestResponse(StrictBaseModel):
    success: bool
    tested_model_name: str
    provider: str
    base_url: str
    api_key_env_name: str
    api_key_configured: bool
    local_api_checks: list[ConnectivityCheck] = Field(default_factory=list)
    provider_api_check: ConnectivityCheck
    message: str


class ModelCredentialSaveRequest(StrictBaseModel):
    model_name: str
    api_key: str


class ModelCredentialResponse(StrictBaseModel):
    success: bool
    model_name: str
    api_key_configured: bool
    message: str
