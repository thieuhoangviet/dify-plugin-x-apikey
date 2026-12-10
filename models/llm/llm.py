"""X-APIKEY Large Language Model with failover, bounded retries, and cache-aware metering."""

from __future__ import annotations

import json
from collections.abc import Generator, Mapping
from typing import Any

import requests
from dify_plugin import OAICompatLargeLanguageModel
from dify_plugin.entities import I18nObject
from dify_plugin.entities.model import (
    AIModelEntity,
    FetchFrom,
    ModelFeature,
    ModelPropertyKey,
    ModelType,
    ParameterRule,
)
from dify_plugin.entities.model.llm import LLMMode, LLMResult
from dify_plugin.entities.model.message import (
    PromptMessage,
    PromptMessageFunction,
    PromptMessageTool,
)
from dify_plugin.errors.model import InvokeBadRequestError
from pydantic import TypeAdapter, ValidationError

from models.gateway import (
    CHAT_COMPLETIONS_URL,
    CONNECT_TIMEOUT_SECONDS,
    INVOKE_READ_TIMEOUT_SECONDS,
    build_auth_headers,
    map_http_error,
    pin_gateway_credentials,
    verify_model_available,
)
from models.metering import (
    StreamUsageCapture,
    apply_cache_aware_cost,
    load_catalog_meta,
)
from models.resilience import (
    DEFAULT_MAX_RETRIES,
    MAX_RETRIES_CAP,
    clamp_retries,
    execute_with_failover,
)

DEFAULT_CONTEXT_SIZE = 128000
DEFAULT_MAX_OUTPUT_TOKENS = 8192
PARAM_FALLBACK_MODEL = "fallback_model"
PARAM_MAX_RETRIES = "max_retries"


def _positive_int(value: Any, default: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


class XApikeyLargeLanguageModel(OAICompatLargeLanguageModel):
    """OpenAI-compatible LLM provider for X-APIKEY with failover and cache-aware cost."""

    def _effective_credentials(self, model: str, credentials: Mapping[str, Any]) -> dict[str, Any]:
        pinned = pin_gateway_credentials(credentials, default_mode="chat")
        if pinned.get("function_calling_type") not in ("tool_call", "no_call"):
            schema = self.get_model_schema(model, pinned)
            features = (schema.features if schema else None) or []
            has_tools = ModelFeature.TOOL_CALL in features or ModelFeature.MULTI_TOOL_CALL in features
            pinned["function_calling_type"] = "tool_call" if has_tools else "no_call"
        return pinned

    def _build_chat_payload(
        self,
        credentials: Mapping[str, Any],
        prompt_messages: list[PromptMessage],
        parameters: dict[str, Any],
        tools: list[PromptMessageTool] | None,
        stop: list[str] | None,
        stream: bool,
    ) -> dict[str, Any]:
        clean_params = {k: v for k, v in parameters.items() if v is not None}

        response_format = clean_params.pop("response_format", None)
        json_schema = clean_params.pop("json_schema", None)
        if response_format == "json_schema":
            if not json_schema:
                raise InvokeBadRequestError("Provide a JSON schema when response_format is json_schema.")
            try:
                parsed_schema = TypeAdapter(dict[str, Any]).validate_json(str(json_schema))
            except ValidationError as exc:
                raise InvokeBadRequestError("json_schema must be a valid JSON object.") from exc
            clean_params["response_format"] = {"type": "json_schema", "json_schema": parsed_schema}
        elif response_format:
            clean_params["response_format"] = {"type": str(response_format)}

        payload: dict[str, Any] = {**clean_params, "stream": stream}
        if stream:
            payload["stream_options"] = {"include_usage": True}

        payload["messages"] = [
            self._convert_prompt_message_to_dict(msg, dict(credentials))
            for msg in prompt_messages
        ]

        if tools and credentials.get("function_calling_type") == "tool_call":
            payload["tools"] = [PromptMessageFunction(function=tool).model_dump() for tool in tools]
            payload.setdefault("tool_choice", "auto")

        if stop:
            payload["stop"] = stop

        return payload

    def _invoke(
        self,
        model: str,
        credentials: dict,
        prompt_messages: list[PromptMessage],
        model_parameters: dict,
        tools: list[PromptMessageTool] | None = None,
        stop: list[str] | None = None,
        stream: bool = True,
        user: str | None = None,
    ) -> LLMResult | Generator:
        del user  # Dify end-user ID is omitted from outbound requests for privacy.

        effective_creds = self._effective_credentials(model, credentials)
        params = dict(model_parameters or {})
        fallback_model = params.pop(PARAM_FALLBACK_MODEL, None)
        max_retries = clamp_retries(params.pop(PARAM_MAX_RETRIES, DEFAULT_MAX_RETRIES))

        effective_tools = tools if effective_creds.get("function_calling_type") == "tool_call" else None
        base_payload = self._build_chat_payload(
            effective_creds,
            prompt_messages,
            params,
            effective_tools,
            stop,
            stream,
        )

        headers = build_auth_headers(str(effective_creds.get("api_key") or ""), json_body=True)

        def send_request(candidate_model: str) -> requests.Response:
            body_bytes = json.dumps(
                {"model": candidate_model, **base_payload},
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8", "backslashreplace")
            return requests.post(
                CHAT_COMPLETIONS_URL,
                headers=headers,
                data=body_bytes,
                timeout=(CONNECT_TIMEOUT_SECONDS, INVOKE_READ_TIMEOUT_SECONDS),
                stream=stream,
            )

        outcome = execute_with_failover(
            send_request,
            model,
            fallback_model=fallback_model if isinstance(fallback_model, str) else None,
            max_retries=max_retries,
        )

        response = outcome.response
        if response is None or response.status_code != 200:
            raise map_http_error(response, outcome.last_error, outcome.attempted_models)

        if response.encoding is None or response.encoding == "ISO-8859-1":
            response.encoding = "utf-8"

        if stream:
            return self._stream_response(
                model=model,
                model_used=outcome.model_used,
                credentials=effective_creds,
                response=response,
                prompt_messages=prompt_messages,
                tools=effective_tools,
            )

        with response:
            result = self._handle_generate_response(
                model,
                effective_creds,
                response,
                prompt_messages,
                tools=effective_tools,
            )
            try:
                raw_json = response.json()
                usage_payload = raw_json.get("usage") if isinstance(raw_json, dict) else None
            except ValueError:
                usage_payload = None

        apply_cache_aware_cost(result.usage, outcome.model_used, usage_payload)
        result.model = outcome.model_used
        return result

    def _stream_response(
        self,
        *,
        model: str,
        model_used: str,
        credentials: dict[str, Any],
        response: requests.Response,
        prompt_messages: list[PromptMessage],
        tools: list[PromptMessageTool] | None,
    ) -> Generator:
        capture = StreamUsageCapture(response)
        for chunk in self._handle_generate_stream_response(
            model,
            credentials,
            capture,
            prompt_messages,
            tools=tools,
        ):
            if chunk.delta.usage is not None:
                apply_cache_aware_cost(chunk.delta.usage, model_used, capture.usage_payload)
            chunk.model = model_used
            yield chunk

    def validate_credentials(self, model: str, credentials: dict) -> None:
        """Verify custom LLM model ID via GET /v1/models without spending tokens."""
        catalog = load_catalog_meta()
        catalog_models = catalog.get("models") if isinstance(catalog, Mapping) else None
        verify_model_available(
            model,
            str(credentials.get("api_key") or ""),
            expected_type="llm",
            catalog_models=catalog_models if isinstance(catalog_models, Mapping) else None,
        )

    def get_customizable_model_schema(self, model: str, credentials: dict) -> AIModelEntity:
        """Build schema for custom LLM models added by ID in Dify."""
        pinned = pin_gateway_credentials(credentials, default_mode="chat")
        context_size = _positive_int(pinned.get("context_size"), DEFAULT_CONTEXT_SIZE)
        max_output = _positive_int(pinned.get("max_tokens_to_sample"), DEFAULT_MAX_OUTPUT_TOKENS)

        features: list[ModelFeature] = []
        if pinned.get("function_calling_type", "tool_call") == "tool_call":
            features.extend(
                [
                    ModelFeature.AGENT_THOUGHT,
                    ModelFeature.TOOL_CALL,
                    ModelFeature.MULTI_TOOL_CALL,
                    ModelFeature.STREAM_TOOL_CALL,
                ]
            )
        if pinned.get("vision_support") == "support":
            features.append(ModelFeature.VISION)
        features.append(ModelFeature.STRUCTURED_OUTPUT)

        catalog = load_catalog_meta()
        catalog_models = catalog.get("models") if isinstance(catalog, Mapping) else {}
        llm_options = sorted(
            name
            for name, info in (catalog_models or {}).items()
            if isinstance(info, Mapping) and info.get("modality") == "chat" and name != model
        )

        rules = [
            ParameterRule.model_validate({"name": "temperature", "use_template": "temperature"}),
            ParameterRule.model_validate({"name": "top_p", "use_template": "top_p"}),
            ParameterRule.model_validate(
                {
                    "name": "max_tokens",
                    "use_template": "max_tokens",
                    "default": min(4096, max_output),
                    "min": 1,
                    "max": max_output,
                }
            ),
            ParameterRule.model_validate(
                {
                    "name": "response_format",
                    "label": {"en_US": "Response format"},
                    "type": "string",
                    "help": {"en_US": "Choose text, json_object, or json_schema."},
                    "required": False,
                    "options": ["text", "json_object", "json_schema"],
                }
            ),
            ParameterRule.model_validate({"name": "json_schema", "use_template": "json_schema"}),
            ParameterRule.model_validate(
                {
                    "name": PARAM_FALLBACK_MODEL,
                    "label": {"en_US": "Fallback model"},
                    "type": "string",
                    "help": {
                        "en_US": (
                            "Optional secondary X-APIKEY model tried if the primary model fails "
                            "with 429 or 5xx before streaming begins."
                        )
                    },
                    "required": False,
                    **({"options": llm_options} if llm_options else {}),
                }
            ),
            ParameterRule.model_validate(
                {
                    "name": PARAM_MAX_RETRIES,
                    "label": {"en_US": "Max retries"},
                    "type": "int",
                    "help": {
                        "en_US": (
                            "Retries per model on 429, 5xx, or connection errors before failing over "
                            "or raising an error."
                        )
                    },
                    "required": False,
                    "default": DEFAULT_MAX_RETRIES,
                    "min": 0,
                    "max": MAX_RETRIES_CAP,
                }
            ),
        ]

        mode_value = str(pinned.get("mode") or LLMMode.CHAT.value)
        return AIModelEntity(
            model=model,
            label=I18nObject(en_US=model),
            model_type=ModelType.LLM,
            fetch_from=FetchFrom.CUSTOMIZABLE_MODEL,
            features=features,
            model_properties={
                ModelPropertyKey.CONTEXT_SIZE: context_size,
                ModelPropertyKey.MODE: mode_value,
            },
            parameter_rules=rules,
            pricing=None,
        )

    def get_num_tokens(
        self,
        model: str,
        credentials: dict,
        prompt_messages: list[PromptMessage],
        tools: list[PromptMessageTool] | None = None,
    ) -> int:
        resolved = self._effective_credentials(model, credentials)
        token_count = super().get_num_tokens(
            model,
            resolved,
            prompt_messages,
            tools,
        )
        return token_count
