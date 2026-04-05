from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any, TypeVar, get_args, get_origin

from pydantic import BaseModel, ValidationError

from config import Settings, get_settings
from schemas.common import NodeName, TokenUsage
from schemas.model_registry import RegisteredModel
from services.model_resolver import ModelResolver


ResponseModelT = TypeVar("ResponseModelT", bound=BaseModel)


@dataclass(frozen=True)
class RuntimeModelConfig:
    model_name: str
    provider: str
    base_url: str
    api_key_env_name: str
    supports_structured_output: bool
    supports_reasoning: bool


@dataclass(frozen=True)
class ModelCallRecord:
    actual_model_called: bool = False
    actual_model_id: str | None = None
    token_usage: TokenUsage = field(default_factory=TokenUsage)


class OpenAIResponsesClient:
    def __init__(
        self,
        settings: Settings | None = None,
        model_resolver: ModelResolver | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.model_resolver = model_resolver or ModelResolver(self.settings)
        self._last_call_record = ModelCallRecord()

    @property
    def enabled(self) -> bool:
        model = self.resolve_runtime_model()
        return bool(self.model_resolver.get_api_key_for_model(self._to_registered_model(model)))

    def get_model_for_node(self, node_name: NodeName) -> str:
        _ = node_name
        return self.resolve_runtime_model().model_name

    def describe_runtime(self) -> dict[str, Any]:
        model = self.resolve_runtime_model()
        return {
            "enabled": self.enabled,
            "prompt_version": self.settings.prompt_version,
            "deterministic_mode": self.settings.deterministic_mode,
            "model_name": model.model_name,
            "provider": model.provider,
        }

    def resolve_runtime_model(self, model_name: str | None = None) -> RuntimeModelConfig:
        model = self.model_resolver.resolve_model(model_name)
        return RuntimeModelConfig(
            model_name=model.model_name,
            provider=model.provider,
            base_url=model.base_url,
            api_key_env_name=model.api_key_env_name,
            supports_structured_output=model.supports_structured_output,
            supports_reasoning=model.supports_reasoning,
        )

    def reset_call_tracking(self) -> None:
        self._last_call_record = ModelCallRecord()

    def get_last_call_record(self) -> ModelCallRecord:
        return self._last_call_record

    def test_connection(self, model_name: str | None = None) -> dict[str, Any]:
        runtime_model = self.resolve_runtime_model(model_name)
        api_key = self.model_resolver.get_api_key_for_model(
            self._to_registered_model(runtime_model)
        )
        if not api_key:
            return {
                "success": False,
                "detail": f"未检测到 {runtime_model.api_key_env_name}，无法测试该模型。",
            }

        try:
            if runtime_model.provider == "deepseek":
                payload = self._call_curl_chat_completion(
                    runtime_model=runtime_model,
                    api_key=api_key,
                    messages=[
                        {
                            "role": "system",
                            "content": "你正在执行接口联通测试。请只返回“测试通过”四个字。",
                        },
                        {
                            "role": "user",
                            "content": "请只返回测试通过，不要解释。",
                        },
                    ],
                    max_tokens=128,
                )
                error_detail = self._extract_curl_error_detail(payload)
                if error_detail:
                    return {
                        "success": False,
                        "detail": error_detail,
                    }
                content = self._extract_chat_text_from_payload(payload)
                if not content:
                    raise RuntimeError("模型返回为空。")
                return {
                    "success": True,
                    "detail": "模型已成功返回，接口联通正常。",
                }
            if runtime_model.provider == "anthropic":
                payload = self._call_curl_anthropic_messages(
                    runtime_model=runtime_model,
                    api_key=api_key,
                    system_prompt="你正在执行接口联通测试。请只返回“测试通过”四个字。",
                    user_content="请只返回测试通过，不要解释。",
                    max_tokens=32,
                )
                error_detail = self._extract_curl_error_detail(payload)
                if error_detail:
                    return {
                        "success": False,
                        "detail": error_detail,
                    }
                content = self._extract_anthropic_text_from_payload(payload)
                if not content:
                    raise RuntimeError("模型返回为空。")
                return {
                    "success": True,
                    "detail": "模型已成功返回，接口联通正常。",
                }
            client = self._build_sdk_client(runtime_model, api_key)
            response = client.chat.completions.create(
                model=runtime_model.model_name,
                messages=[
                    {
                        "role": "system",
                        "content": "你正在执行接口联通测试。请只返回“测试通过”四个字。",
                    },
                    {
                        "role": "user",
                        "content": "请只返回测试通过，不要解释。",
                    },
                ],
                max_tokens=32,
            )
            content = self._extract_chat_text(response)
            if not content:
                raise RuntimeError("模型返回为空。")
            return {
                "success": True,
                "detail": "模型已成功返回，接口联通正常。",
            }
        except Exception as exc:
            return {
                "success": False,
                "detail": f"模型接口调用失败：{str(exc)[:240]}",
            }

    def structured_response(
        self,
        *,
        node_name: NodeName,
        prompt: str,
        input_payload: dict[str, Any],
        response_model: type[ResponseModelT],
    ) -> ResponseModelT:
        self.reset_call_tracking()
        runtime_model = self.resolve_runtime_model()
        if not runtime_model.supports_structured_output:
            raise RuntimeError(
                f"Model {runtime_model.model_name} does not support structured output."
            )

        api_key = self.model_resolver.get_api_key_for_model(
            self._to_registered_model(runtime_model)
        )
        if not api_key:
            raise RuntimeError(
                f"Model {runtime_model.model_name} requires {runtime_model.api_key_env_name} to be configured."
            )

        client = self._build_sdk_client(runtime_model, api_key)
        if runtime_model.provider == "openai":
            return self._call_openai_responses(
                client=client,
                runtime_model=runtime_model,
                prompt=prompt,
                input_payload=input_payload,
                response_model=response_model,
            )
        if runtime_model.provider == "anthropic":
            return self._call_anthropic_messages_json(
                runtime_model=runtime_model,
                prompt=prompt,
                input_payload=input_payload,
                response_model=response_model,
            )
        return self._call_openai_compatible_chat_json(
            client=client,
            runtime_model=runtime_model,
            prompt=prompt,
            input_payload=input_payload,
            response_model=response_model,
        )

    def _call_openai_responses(
        self,
        *,
        client: Any,
        runtime_model: RuntimeModelConfig,
        prompt: str,
        input_payload: dict[str, Any],
        response_model: type[ResponseModelT],
    ) -> ResponseModelT:
        response = client.responses.parse(
            model=runtime_model.model_name,
            input=[
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(input_payload, ensure_ascii=False, indent=2),
                },
            ],
            text_format=response_model,
        )
        self._last_call_record = ModelCallRecord(
            actual_model_called=True,
            actual_model_id=getattr(response, "model", None) or runtime_model.model_name,
            token_usage=self._normalize_token_usage(getattr(response, "usage", None)),
        )
        parsed = getattr(response, "output_parsed", None)
        if parsed is None:
            raise RuntimeError("Structured response parsing returned no output.")
        return parsed

    def _call_openai_compatible_chat_json(
        self,
        *,
        client: Any,
        runtime_model: RuntimeModelConfig,
        prompt: str,
        input_payload: dict[str, Any],
        response_model: type[ResponseModelT],
    ) -> ResponseModelT:
        system_prompt = self._ensure_json_prompt(prompt)
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": json.dumps(input_payload, ensure_ascii=False, indent=2),
            },
        ]
        request_kwargs = {
            "model": runtime_model.model_name,
            "messages": messages,
            "max_tokens": 16384,
        }
        try:
            if self._should_request_json_object(runtime_model):
                response = client.chat.completions.create(
                    **request_kwargs,
                    response_format={"type": "json_object"},
                )
            else:
                response = client.chat.completions.create(**request_kwargs)
            self._last_call_record = ModelCallRecord(
                actual_model_called=True,
                actual_model_id=getattr(response, "model", None) or runtime_model.model_name,
                token_usage=self._normalize_token_usage(getattr(response, "usage", None)),
            )
            content = response.choices[0].message.content
        except Exception as exc:
            if "json_object" in str(exc):
                response = client.chat.completions.create(
                    **request_kwargs,
                )
                self._last_call_record = ModelCallRecord(
                    actual_model_called=True,
                    actual_model_id=getattr(response, "model", None) or runtime_model.model_name,
                    token_usage=self._normalize_token_usage(getattr(response, "usage", None)),
                )
                content = response.choices[0].message.content
            elif runtime_model.provider == "deepseek":
                payload = self._call_curl_chat_completion(
                    runtime_model=runtime_model,
                    api_key=self.model_resolver.get_api_key_for_model(self._to_registered_model(runtime_model)) or "",
                    messages=messages,
                    max_tokens=request_kwargs["max_tokens"],
                    response_format={"type": "json_object"} if self._should_request_json_object(runtime_model) else None,
                )
                self._last_call_record = ModelCallRecord(
                    actual_model_called=True,
                    actual_model_id=str(payload.get("model") or runtime_model.model_name),
                    token_usage=self._normalize_token_usage(payload.get("usage")),
                )
                error_detail = self._extract_curl_error_detail(payload)
                if error_detail:
                    raise RuntimeError(error_detail) from exc
                content = self._extract_chat_text_from_payload(payload)
            else:
                raise
        if not content:
            raise RuntimeError(
                f"Structured response content was empty for {runtime_model.model_name}."
            )
        try:
            return response_model.model_validate_json(self._extract_json_text(content))
        except ValidationError:
            try:
                pruned_payload = self._prune_unknown_fields(
                    json.loads(self._extract_json_text(content)),
                    response_model,
                )
                return response_model.model_validate(pruned_payload)
            except Exception as exc:
                raise RuntimeError(
                    f"Failed to validate structured output from model {runtime_model.model_name}."
                ) from exc
        except Exception as exc:
            raise RuntimeError(
                f"Failed to validate structured output from model {runtime_model.model_name}."
            ) from exc

    def _call_anthropic_messages_json(
        self,
        *,
        runtime_model: RuntimeModelConfig,
        prompt: str,
        input_payload: dict[str, Any],
        response_model: type[ResponseModelT],
    ) -> ResponseModelT:
        system_prompt = self._ensure_json_prompt(prompt)
        api_key = self.model_resolver.get_api_key_for_model(
            self._to_registered_model(runtime_model)
        )
        if not api_key:
            raise RuntimeError(
                f"Model {runtime_model.model_name} requires {runtime_model.api_key_env_name} to be configured."
            )

        payload = self._call_curl_anthropic_messages(
            runtime_model=runtime_model,
            api_key=api_key,
            system_prompt=system_prompt,
            user_content=json.dumps(input_payload, ensure_ascii=False, indent=2),
            max_tokens=16384,
        )
        self._last_call_record = ModelCallRecord(
            actual_model_called=True,
            actual_model_id=str(payload.get("model") or runtime_model.model_name),
            token_usage=self._normalize_token_usage(payload.get("usage")),
        )
        error_detail = self._extract_curl_error_detail(payload)
        if error_detail:
            raise RuntimeError(error_detail)
        content = self._extract_anthropic_text_from_payload(payload)
        if not content:
            raise RuntimeError(
                f"Structured response content was empty for {runtime_model.model_name}."
            )
        try:
            return response_model.model_validate_json(self._extract_json_text(content))
        except ValidationError:
            try:
                pruned_payload = self._prune_unknown_fields(
                    json.loads(self._extract_json_text(content)),
                    response_model,
                )
                return response_model.model_validate(pruned_payload)
            except Exception as exc:
                raise RuntimeError(
                    f"Failed to validate structured output from model {runtime_model.model_name}."
                ) from exc
        except Exception as exc:
            raise RuntimeError(
                f"Failed to validate structured output from model {runtime_model.model_name}."
            ) from exc

    @staticmethod
    def _extract_chat_text(response: Any) -> str:
        try:
            content = response.choices[0].message.content
        except Exception:
            return ""
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            fragments: list[str] = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    fragments.append(str(item.get("text") or ""))
                elif hasattr(item, "text"):
                    fragments.append(str(getattr(item, "text") or ""))
                else:
                    fragments.append(str(item))
            return "".join(fragments).strip()
        return str(content).strip()

    @staticmethod
    def _normalize_token_usage(usage_obj: Any) -> TokenUsage:
        if usage_obj is None:
            return TokenUsage()
        if hasattr(usage_obj, "model_dump"):
            usage_obj = usage_obj.model_dump()
        elif not isinstance(usage_obj, dict):
            usage_obj = {
                key: value
                for key, value in vars(usage_obj).items()
                if not key.startswith("_")
            }
        input_tokens = int(
            usage_obj.get("input_tokens")
            or usage_obj.get("prompt_tokens")
            or usage_obj.get("inputTokens")
            or 0
        )
        output_tokens = int(
            usage_obj.get("output_tokens")
            or usage_obj.get("completion_tokens")
            or usage_obj.get("outputTokens")
            or 0
        )
        total_tokens = int(
            usage_obj.get("total_tokens")
            or usage_obj.get("totalTokens")
            or (input_tokens + output_tokens)
        )
        return TokenUsage(
            input_tokens=max(0, input_tokens),
            output_tokens=max(0, output_tokens),
            total_tokens=max(0, total_tokens),
        )

    def _build_sdk_client(self, runtime_model: RuntimeModelConfig, api_key: str) -> Any:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError(
                "The 'openai' package is required for real model mode. "
                "Install project dependencies before enabling model mode."
            ) from exc

        return OpenAI(api_key=api_key, base_url=runtime_model.base_url)

    @staticmethod
    def _should_request_json_object(runtime_model: RuntimeModelConfig) -> bool:
        return runtime_model.provider != "anthropic"

    @staticmethod
    def _to_registered_model(runtime_model: RuntimeModelConfig) -> RegisteredModel:
        return RegisteredModel(
            model_name=runtime_model.model_name,
            provider=runtime_model.provider,
            base_url=runtime_model.base_url,
            api_key_env_name=runtime_model.api_key_env_name,
            supports_structured_output=runtime_model.supports_structured_output,
            supports_reasoning=runtime_model.supports_reasoning,
            is_enabled=True,
        )

    @staticmethod
    def _ensure_json_prompt(prompt: str) -> str:
        if "json" in prompt.lower():
            return prompt
        return f"{prompt}\n\nOutput requirement: return valid JSON only."

    @staticmethod
    def _extract_json_text(content: str) -> str:
        stripped = content.strip()
        if stripped.startswith("```"):
            fenced = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
            fenced = re.sub(r"\s*```$", "", fenced)
            return fenced.strip()
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end != -1 and end > start:
            return stripped[start : end + 1]
        return stripped

    @staticmethod
    def _extract_chat_text_from_payload(payload: dict[str, Any]) -> str:
        choices = payload.get("choices") or []
        if not choices:
            return ""
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, str):
            text = content.strip()
            if text:
                return text
        if isinstance(content, list):
            fragments: list[str] = []
            for item in content:
                if isinstance(item, dict):
                    fragments.append(str(item.get("text") or item.get("content") or ""))
                else:
                    fragments.append(str(item))
            text = "".join(fragments).strip()
            if text:
                return text
        text = str(content or "").strip()
        if text:
            return text
        reasoning = message.get("reasoning_content")
        if isinstance(reasoning, str):
            return reasoning.strip()
        if isinstance(reasoning, list):
            return "".join(str(item) for item in reasoning).strip()
        return ""

    @staticmethod
    def _extract_anthropic_text_from_payload(payload: dict[str, Any]) -> str:
        content = payload.get("content") or []
        if isinstance(content, str):
            return content.strip()
        if not isinstance(content, list):
            return ""
        fragments: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                fragments.append(str(item.get("text") or ""))
            else:
                fragments.append(str(item or ""))
        return "".join(fragments).strip()

    @staticmethod
    def _extract_curl_error_detail(payload: dict[str, Any]) -> str | None:
        raw_text = str(payload.get("_raw_text") or "").strip()
        if raw_text:
            if "404 page not found" in raw_text.lower():
                return "当前 base_url 可以访问，但兼容接口路径不存在。请改成真正支持 OpenAI 兼容 chat/completions 的地址。"
            return raw_text[:240]
        error = payload.get("error")
        if not isinstance(error, dict):
            return None
        message = str(error.get("message") or "模型接口返回错误。")
        error_type = str(error.get("type") or error.get("code") or "").strip()
        if "forbidden" in message.lower() or "forbidden" in error_type.lower():
            return "服务端拒绝了当前请求，通常是账号权限、地区限制或该 key 不支持这个接口。"
        return message

    def _call_curl_chat_completion(
        self,
        *,
        runtime_model: RuntimeModelConfig,
        api_key: str,
        messages: list[dict[str, Any]],
        max_tokens: int,
        response_format: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        curl_bin = shutil.which("curl.exe") or shutil.which("curl")
        if not curl_bin:
            raise RuntimeError("系统未找到 curl，无法执行兼容回退。")

        url = self._build_curl_chat_url(runtime_model)
        payload: dict[str, Any] = {
            "model": runtime_model.model_name,
            "messages": messages,
            "max_tokens": max_tokens,
        }
        if response_format:
            payload["response_format"] = response_format

        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".json", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            temp_path = handle.name
        try:
            args = [
                curl_bin,
                "--silent",
                "--show-error",
                "--max-time",
                "60",
                url,
                "-H",
                f"Authorization: Bearer {api_key}",
                "-H",
                "Content-Type: application/json",
                "--data",
                f"@{temp_path}",
            ]
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                check=False,
            )
            if result.returncode != 0:
                raise RuntimeError(result.stderr.strip() or "curl 调用失败。")
            try:
                return json.loads(result.stdout)
            except json.JSONDecodeError:
                return {"_raw_text": result.stdout.strip()}
        finally:
            try:
                os.unlink(temp_path)
            except OSError:
                pass

    def _call_curl_anthropic_messages(
        self,
        *,
        runtime_model: RuntimeModelConfig,
        api_key: str,
        system_prompt: str,
        user_content: str,
        max_tokens: int,
    ) -> dict[str, Any]:
        curl_bin = shutil.which("curl.exe") or shutil.which("curl")
        if not curl_bin:
            raise RuntimeError("系统未找到 curl，无法执行 Anthropic 兼容调用。")

        url = self._build_anthropic_messages_url(runtime_model)
        payload: dict[str, Any] = {
            "model": runtime_model.model_name,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_content}],
            "max_tokens": max_tokens,
        }

        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".json", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            temp_path = handle.name
        try:
            args = [
                curl_bin,
                "--silent",
                "--show-error",
                "--max-time",
                "60",
                url,
                "-H",
                f"x-api-key: {api_key}",
                "-H",
                "anthropic-version: 2023-06-01",
                "-H",
                "Content-Type: application/json",
                "--data",
                f"@{temp_path}",
            ]
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                check=False,
            )
            if result.returncode != 0:
                raise RuntimeError(result.stderr.strip() or "curl 调用失败。")
            try:
                return json.loads(result.stdout)
            except json.JSONDecodeError:
                return {"_raw_text": result.stdout.strip()}
        finally:
            try:
                os.unlink(temp_path)
            except OSError:
                pass

    @staticmethod
    def _build_curl_chat_url(runtime_model: RuntimeModelConfig) -> str:
        base = runtime_model.base_url.rstrip("/")
        if runtime_model.provider == "deepseek" and base.endswith("/v1"):
            base = base[:-3]
        return f"{base}/chat/completions"

    @staticmethod
    def _build_anthropic_messages_url(runtime_model: RuntimeModelConfig) -> str:
        base = runtime_model.base_url.rstrip("/")
        if base.endswith("/v1"):
            return f"{base}/messages"
        return f"{base}/v1/messages"

    @classmethod
    def _prune_unknown_fields(cls, payload: Any, schema_type: Any) -> Any:
        origin = get_origin(schema_type)
        if origin is list:
            item_type = get_args(schema_type)[0] if get_args(schema_type) else Any
            if not isinstance(payload, list):
                return payload
            return [cls._prune_unknown_fields(item, item_type) for item in payload]

        if origin in {dict, tuple, set}:
            return payload

        if origin is not None:
            non_none_args = [arg for arg in get_args(schema_type) if arg is not type(None)]
            for arg in non_none_args:
                if cls._is_supported_schema(arg):
                    return cls._prune_unknown_fields(payload, arg)
            return payload

        if cls._is_model_type(schema_type):
            if not isinstance(payload, dict):
                return payload
            pruned: dict[str, Any] = {}
            for field_name, field in schema_type.model_fields.items():
                if field_name in payload:
                    pruned[field_name] = cls._prune_unknown_fields(payload[field_name], field.annotation)
            return pruned

        return payload

    @staticmethod
    def _is_model_type(schema_type: Any) -> bool:
        return isinstance(schema_type, type) and issubclass(schema_type, BaseModel)

    @classmethod
    def _is_supported_schema(cls, schema_type: Any) -> bool:
        origin = get_origin(schema_type)
        if origin is list:
            return True
        return cls._is_model_type(schema_type)
