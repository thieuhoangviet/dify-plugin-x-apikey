"""Tests for XApikeyLargeLanguageModel: failover, retries, cache-aware cost, tools, vision, schemas."""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from unittest import mock

import pytest
import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dify_plugin.entities.model import AIModelEntity, ModelPropertyKey
from dify_plugin.entities.model.message import (
    ImagePromptMessageContent,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
    UserPromptMessage,
)
from dify_plugin.errors.model import (
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeServerUnavailableError,
)

from models.llm.llm import XApikeyLargeLanguageModel
from models.metering import compute_llm_cost_usd
from models.resilience import execute_with_failover

LLM_DIR = ROOT / "models" / "llm"
DEFAULT_MODEL = "deepseek-v4.1-flash-1017"
CHAT_URL = "https://api.x-apikey.com/v1/chat/completions"


def load_llm_schemas() -> list[dict]:
    return [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted(LLM_DIR.glob("*.yaml"))
        if not path.name.startswith("_")
    ]


def make_llm() -> XApikeyLargeLanguageModel:
    entities = [AIModelEntity.model_validate({**item, "fetch_from": "predefined-model"}) for item in load_llm_schemas()]
    return XApikeyLargeLanguageModel(entities)


class FakeHttpResponse:
    def __init__(self, status_code: int = 200, json_body: dict | None = None, stream_bytes: bytes = b"", headers: dict | None = None):
        self.status_code = status_code
        self._json_body = json_body
        self._stream_bytes = stream_bytes
        self.headers = headers or {}
        self.encoding = "utf-8"
        self.closed = False

    def json(self) -> dict:
        if self._json_body is None:
            raise ValueError("No JSON body")
        return self._json_body

    @property
    def text(self) -> str:
        return json.dumps(self._json_body) if self._json_body is not None else ""

    def iter_content(self, chunk_size: int | None = 512, decode_unicode: bool = False):
        if self._stream_bytes:
            yield self._stream_bytes

    def iter_lines(self, *args, **kwargs):
        for line in self._stream_bytes.decode("utf-8").splitlines():
            yield line

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def sse_bytes(*events: dict) -> bytes:
    chunks = [f"data: {json.dumps(ev)}\n\n" for ev in events]
    chunks.append("data: [DONE]\n\n")
    return "".join(chunks).encode("utf-8")


def sample_messages():
    return [
        SystemPromptMessage(content="Be concise."),
        UserPromptMessage(content="Hello"),
    ]


WEATHER_TOOL = PromptMessageTool(
    name="get_weather",
    description="Get weather for a city",
    parameters={
        "type": "object",
        "properties": {"city": {"type": "string"}},
        "required": ["city"],
    },
)


def test_non_stream_invoke_strips_plugin_params_and_computes_cache_cost():
    payload = {
        "id": "chatcmpl-1",
        "model": DEFAULT_MODEL,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hi"}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": 1000000,
            "completion_tokens": 1000000,
            "total_tokens": 2000000,
            "prompt_tokens_details": {"cached_tokens": 500000},
        },
    }
    llm = make_llm()
    with mock.patch("requests.post", return_value=FakeHttpResponse(200, payload)) as post_mock:
        result = llm._invoke(
            DEFAULT_MODEL,
            {"api_key": "secret-123"},
            sample_messages(),
            {"temperature": 0.2, "max_tokens": 128, "fallback_model": "gpt-6-luna", "max_retries": 2},
            stream=False,
            user="dify-user-999",
        )

    assert post_mock.call_args.args[0] == CHAT_URL
    sent_body = json.loads(post_mock.call_args.kwargs["data"].decode("utf-8"))
    assert sent_body["model"] == DEFAULT_MODEL
    assert "fallback_model" not in sent_body
    assert "max_retries" not in sent_body
    assert "user" not in sent_body
    assert result.message.content == "Hi"
    # 500k uncached * 374 + 500k cached * 125 + 1M output * 1498 = 1747.5 VND / 26000 = 0.0672115 USD
    expected = compute_llm_cost_usd(DEFAULT_MODEL, payload["usage"])
    assert expected == Decimal("0.0672115")
    assert result.usage.total_price == expected


def test_stream_invoke_applies_cache_aware_cost():
    chunk_base = {"id": "c1", "object": "chat.completion.chunk", "created": 1, "model": DEFAULT_MODEL}
    stream = sse_bytes(
        {**chunk_base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Hello"}, "finish_reason": None}]},
        {**chunk_base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        {
            **chunk_base,
            "choices": [],
            "usage": {
                "prompt_tokens": 1000000,
                "completion_tokens": 0,
                "total_tokens": 1000000,
                "prompt_tokens_details": {"cached_tokens": 1000000},
            },
        },
    )
    llm = make_llm()
    headers = {"Content-Type": "text/event-stream"}
    with mock.patch("requests.post", return_value=FakeHttpResponse(200, stream_bytes=stream, headers=headers)):
        chunks = list(llm._invoke(DEFAULT_MODEL, {"api_key": "k"}, sample_messages(), {"max_tokens": 64}, stream=True))

    final_usage = next(c.delta.usage for c in reversed(chunks) if c.delta.usage is not None)
    # 1M cached read * 125 VND / 26000 = 0.0048077 USD
    assert final_usage.total_price == Decimal("0.0048077")


def test_failover_retries_and_switches_to_fallback_model():
    resp_429 = FakeHttpResponse(429, {"error": {"message": "rate limit"}}, headers={"Retry-After": "1"})
    resp_503 = FakeHttpResponse(503, {"error": {"message": "overloaded"}})
    resp_ok = FakeHttpResponse(
        200,
        {
            "id": "c2",
            "model": "gpt-6-luna",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "Recovered"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        },
    )
    sleeps: list[float] = []
    calls: list[str] = []

    def fake_send(model_id: str) -> FakeHttpResponse:
        calls.append(model_id)
        return [resp_429, resp_503, resp_ok][len(calls) - 1]

    outcome = execute_with_failover(
        fake_send,
        "gpt-6.2-sol",
        fallback_model="gpt-6-luna",
        max_retries=1,
        sleep_fn=sleeps.append,
    )
    assert calls == ["gpt-6.2-sol", "gpt-6.2-sol", "gpt-6-luna"]
    assert sleeps == [1.0]
    assert outcome.model_used == "gpt-6-luna"
    assert outcome.response is resp_ok


def test_no_retry_on_client_or_auth_errors():
    llm = make_llm()
    with mock.patch("requests.post", return_value=FakeHttpResponse(401, {"error": {"message": "bad key"}})) as post_mock:
        with pytest.raises(InvokeAuthorizationError):
            llm._invoke(DEFAULT_MODEL, {"api_key": "bad"}, sample_messages(), {"max_retries": 3, "fallback_model": "gpt-6-luna"}, stream=False)
    assert post_mock.call_count == 1

    with mock.patch("requests.post", return_value=FakeHttpResponse(503, {"error": {"message": "down"}})):
        with pytest.raises(InvokeServerUnavailableError):
            llm._invoke(DEFAULT_MODEL, {"api_key": "k"}, sample_messages(), {"max_retries": 0}, stream=False)


def test_tool_calls_and_vision_and_structured_output():
    llm = make_llm()
    tool_resp = FakeHttpResponse(
        200,
        {
            "id": "c3",
            "model": DEFAULT_MODEL,
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {"id": "call_1", "type": "function", "function": {"name": "get_weather", "arguments": '{"city":"Hanoi"}'}}
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    )
    with mock.patch("requests.post", return_value=tool_resp) as post_mock:
        res = llm._invoke(DEFAULT_MODEL, {"api_key": "k"}, sample_messages(), {}, tools=[WEATHER_TOOL], stream=False)
    assert res.message.tool_calls[0].function.name == "get_weather"
    sent_tool_body = json.loads(post_mock.call_args.kwargs["data"].decode("utf-8"))
    assert sent_tool_body["tools"][0]["function"]["name"] == "get_weather"

    creds = {"api_key": "k", "vision_support": "support", "function_calling_type": "tool_call", "context_size": "200000", "max_tokens_to_sample": "16384"}
    schema_obj = {"name": "out", "schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}}}
    img = ImagePromptMessageContent(format="png", mime_type="image/png", base64_data="AAAA")
    vision_msgs = [UserPromptMessage(content=[TextPromptMessageContent(data="Describe"), img])]
    ok_resp = FakeHttpResponse(
        200,
        {
            "id": "c4",
            "model": "custom-vision",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"ok":true}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25},
        },
    )
    with mock.patch("requests.post", return_value=ok_resp) as post_mock2:
        llm._invoke(
            "custom-vision",
            creds,
            vision_msgs,
            {"response_format": "json_schema", "json_schema": json.dumps(schema_obj)},
            stream=False,
        )
    body2 = json.loads(post_mock2.call_args.kwargs["data"].decode("utf-8"))
    assert body2["response_format"] == {"type": "json_schema", "json_schema": schema_obj}
    assert body2["messages"][0]["content"][1]["type"] == "image_url"

    with pytest.raises(InvokeBadRequestError, match="JSON schema"):
        llm._invoke(DEFAULT_MODEL, {"api_key": "k"}, sample_messages(), {"response_format": "json_schema"}, stream=False)


def test_customizable_schema_and_predefined_yaml_files():
    llm = make_llm()
    custom = llm.get_customizable_model_schema(
        "custom-model",
        {"api_key": "k", "context_size": "262144", "max_tokens_to_sample": "16384", "vision_support": "support"},
    )
    assert custom.model_properties[ModelPropertyKey.CONTEXT_SIZE] == 262144
    assert any(r.name == "fallback_model" for r in custom.parameter_rules)

    schemas = load_llm_schemas()
    position = yaml.safe_load((LLM_DIR / "_position.yaml").read_text(encoding="utf-8"))
    assert len(schemas) == 11
    assert sorted(position) == sorted(item["model"] for item in schemas)
    for item in schemas:
        assert item["pricing"]["currency"] == "USD"
        assert float(item["pricing"]["input"]) > 0
        assert float(item["pricing"]["output"]) > 0
