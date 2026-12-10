"""Tests for X-APIKEY gateway validation, model classification, and error mapping."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dify_plugin.core.model_factory import ModelFactory
from dify_plugin.core.utils.yaml_loader import load_yaml_file
from dify_plugin.entities.model.provider import ModelProviderConfiguration
from dify_plugin.errors.model import (
    CredentialsValidateFailedError,
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeConnectionError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)

from models.gateway import (
    MODELS_URL,
    classify_model_id,
    fetch_authorized_models,
    map_http_error,
    verify_model_available,
)
from provider.x_apikey import XApikeyModelProvider


def make_json_response(status_code: int, payload: dict, headers: dict | None = None) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp.headers.update(headers or {})
    resp._content = json.dumps(payload).encode("utf-8")
    resp._content_consumed = True
    return resp


def make_provider() -> XApikeyModelProvider:
    cfg = ModelProviderConfiguration(**load_yaml_file(str(ROOT / "provider" / "x_apikey.yaml")))
    return XApikeyModelProvider(cfg, ModelFactory(cfg, ROOT))


def test_provider_validation_succeeds_with_active_models():
    resp = make_json_response(200, {"data": [{"id": "deepseek-v4.1-flash-1017"}, {"id": "text-embedding-3-small"}]})
    with mock.patch("requests.get", return_value=resp) as get_mock:
        make_provider().validate_provider_credentials({"api_key": "secret-token-value"})
    assert get_mock.call_args.args[0] == MODELS_URL
    assert get_mock.call_args.kwargs["headers"]["Authorization"] == "Bearer secret-token-value"


def test_provider_validation_rejects_empty_or_invalid_key():
    with pytest.raises(CredentialsValidateFailedError, match="Enter an X-APIKEY API key"):
        fetch_authorized_models("")

    resp_401 = make_json_response(401, {"error": {"code": "invalid_api_key", "message": "Invalid"}})
    with mock.patch("requests.get", return_value=resp_401):
        with pytest.raises(CredentialsValidateFailedError, match="HTTP 401"):
            make_provider().validate_provider_credentials({"api_key": "bad-key"})


def test_provider_validation_rejects_when_no_supported_models_enabled():
    resp = make_json_response(200, {"data": [{"id": "gpt-2.6-flare-4k"}, {"id": "jev-1.13"}]})
    with mock.patch("requests.get", return_value=resp):
        with pytest.raises(CredentialsValidateFailedError, match="no active LLM or text embedding"):
            make_provider().validate_provider_credentials({"api_key": "k"})


def test_verify_model_available_checks_type_and_presence():
    resp = make_json_response(
        200,
        {"data": [{"id": "deepseek-v4.1-flash-1017"}, {"id": "text-embedding-3-small"}, {"id": "gpt-2.6-flare"}]},
    )
    with mock.patch("requests.get", return_value=resp):
        verify_model_available("deepseek-v4.1-flash-1017", "k", "llm")

    resp2 = make_json_response(200, {"data": [{"id": "text-embedding-3-small"}]})
    with mock.patch("requests.get", return_value=resp2):
        with pytest.raises(CredentialsValidateFailedError, match="classified as 'text-embedding'"):
            verify_model_available("text-embedding-3-small", "k", "llm")

    resp3 = make_json_response(200, {"data": [{"id": "deepseek-v4.1-flash-1017"}]})
    with mock.patch("requests.get", return_value=resp3):
        with pytest.raises(CredentialsValidateFailedError, match="not available"):
            verify_model_available("unknown-model", "k", "llm")


def test_classify_model_id_heuristics():
    assert classify_model_id("text-embedding-3-large") == "text-embedding"
    assert classify_model_id("gpt-2.6-sunburst-4k") == "image"
    assert classify_model_id("jev-1.14") == "decisions"
    assert classify_model_id("gpt-6.2-sol") == "llm"


def test_map_http_error_categories_and_no_secret_leak():
    err_401 = map_http_error(
        make_json_response(401, {"error": {"code": "auth", "message": "bad"}}, {"x-request-id": "req-1"}),
        None,
        ["gpt-6.2-sol (401)"],
    )
    assert isinstance(err_401, InvokeAuthorizationError)
    assert "req-1" in str(err_401)

    assert isinstance(map_http_error(make_json_response(429, {}), None, ["m (429)"]), InvokeRateLimitError)
    assert isinstance(map_http_error(make_json_response(503, {}), None, ["m (503)"]), InvokeServerUnavailableError)
    assert isinstance(map_http_error(make_json_response(400, {}), None, ["m (400)"]), InvokeBadRequestError)
    assert isinstance(map_http_error(None, requests.ReadTimeout("timeout"), ["m (ReadTimeout)"]), InvokeConnectionError)
