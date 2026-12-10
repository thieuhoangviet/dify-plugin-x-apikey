"""Fixed HTTPS endpoints, credential checks, and error translation for X-APIKEY."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import requests
from dify_plugin.errors.model import (
    CredentialsValidateFailedError,
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeConnectionError,
    InvokeError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)

GATEWAY_BASE_URL = "https://api.x-apikey.com/v1"
CHAT_COMPLETIONS_URL = f"{GATEWAY_BASE_URL}/chat/completions"
EMBEDDINGS_URL = f"{GATEWAY_BASE_URL}/embeddings"
MODELS_URL = f"{GATEWAY_BASE_URL}/models"

CONNECT_TIMEOUT_SECONDS = 10
LIST_READ_TIMEOUT_SECONDS = 30
INVOKE_READ_TIMEOUT_SECONDS = 300

_IMAGE_PREFIXES = ("gpt-2.6-", "dall-e", "imagen", "flux", "midjourney")
_DECISION_PREFIXES = ("jev-",)


def build_auth_headers(api_key: str, *, json_body: bool = False) -> dict[str, str]:
    """Construct authorization headers without exposing credentials in logs."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    if json_body:
        headers["Content-Type"] = "application/json"
        headers["Accept-Charset"] = "utf-8"
    return headers


def pin_gateway_credentials(credentials: Mapping[str, Any], *, default_mode: str = "chat") -> dict[str, Any]:
    """Return a copy of credentials pinned to the fixed X-APIKEY gateway URL."""
    pinned = dict(credentials)
    pinned["endpoint_url"] = GATEWAY_BASE_URL
    pinned.setdefault("mode", default_mode)
    return pinned


def classify_model_id(model_id: str, catalog_models: Mapping[str, Mapping[str, Any]] | None = None) -> str:
    """Classify a model ID into 'llm', 'text-embedding', 'image', or 'decisions'."""
    if catalog_models and model_id in catalog_models:
        modality = str(catalog_models[model_id].get("modality") or "").lower()
        model_type = str(catalog_models[model_id].get("model_type") or "").lower()
        if modality == "embedding" or model_type == "embedding":
            return "text-embedding"
        if modality == "image" or model_type == "image":
            return "image"
        if modality == "decisions" or model_type == "decisions":
            return "decisions"
        return "llm"

    lowered = model_id.strip().lower()
    if "embedding" in lowered:
        return "text-embedding"
    if lowered.startswith(_IMAGE_PREFIXES):
        return "image"
    if lowered.startswith(_DECISION_PREFIXES):
        return "decisions"
    return "llm"


def is_supported_model_entry(
    entry: Mapping[str, Any],
    catalog_models: Mapping[str, Mapping[str, Any]] | None = None,
) -> bool:
    """Return True when the /v1/models entry corresponds to a supported LLM or embedding model."""
    model_id = entry.get("id")
    if not isinstance(model_id, str) or not model_id.strip():
        return False
    return classify_model_id(model_id, catalog_models) in {"llm", "text-embedding"}


def extract_error_details(response: requests.Response) -> tuple[str | None, str | None, str | None]:
    """Safely parse (error_code, error_message, request_id) from a gateway error response."""
    request_id = response.headers.get("x-request-id") or response.headers.get("x-oneapi-request-id")
    try:
        payload = response.json()
    except ValueError:
        text = (response.text or "").strip()
        return None, (text[:240] if text else None), request_id

    if not isinstance(payload, dict):
        return None, None, request_id

    err = payload.get("error")
    if isinstance(err, dict):
        code = err.get("code")
        message = err.get("message")
        return (
            str(code) if code is not None else None,
            str(message) if message is not None else None,
            request_id,
        )
    if isinstance(err, str):
        return None, err, request_id
    if "message" in payload:
        return None, str(payload["message"]), request_id
    return None, None, request_id


def fetch_authorized_models(api_key: str) -> list[dict[str, Any]]:
    """Query GET /v1/models to validate an API key with zero token usage."""
    cleaned_key = str(api_key or "").strip()
    if not cleaned_key:
        raise CredentialsValidateFailedError("Enter an X-APIKEY API key.")

    try:
        response = requests.get(
            MODELS_URL,
            headers=build_auth_headers(cleaned_key),
            timeout=(CONNECT_TIMEOUT_SECONDS, LIST_READ_TIMEOUT_SECONDS),
        )
    except requests.RequestException as exc:
        raise CredentialsValidateFailedError(
            f"Unable to reach X-APIKEY gateway ({type(exc).__name__})."
        ) from exc

    with response:
        if response.status_code in (401, 403):
            raise CredentialsValidateFailedError(
                f"X-APIKEY rejected the API key (HTTP {response.status_code}). "
                "Verify your key in the X-APIKEY dashboard."
            )
        if response.status_code != 200:
            code, msg, req_id = extract_error_details(response)
            detail = ": ".join(part for part in (code, msg) if part) or f"HTTP {response.status_code}"
            raise CredentialsValidateFailedError(
                f"X-APIKEY GET /v1/models failed ({detail}, request ID {req_id or 'n/a'})."
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise CredentialsValidateFailedError("X-APIKEY returned invalid JSON from /v1/models.") from exc

    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        raise CredentialsValidateFailedError("X-APIKEY returned an unexpected /v1/models schema.")
    return [item for item in data if isinstance(item, dict) and isinstance(item.get("id"), str)]


def verify_model_available(
    model_id: str,
    api_key: str,
    expected_type: str,
    catalog_models: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    """Validate that `model_id` is enabled for `api_key` and matches `expected_type`."""
    cleaned_model = str(model_id or "").strip()
    if not cleaned_model:
        raise CredentialsValidateFailedError("Model ID must not be empty.")

    entries = {item["id"]: item for item in fetch_authorized_models(api_key)}
    if cleaned_model not in entries:
        raise CredentialsValidateFailedError(
            f"Model '{cleaned_model}' is not available for this API key in GET /v1/models."
        )

    detected_type = classify_model_id(cleaned_model, catalog_models)
    if detected_type != expected_type:
        raise CredentialsValidateFailedError(
            f"Model '{cleaned_model}' is classified as '{detected_type}', not '{expected_type}'."
        )


def map_http_error(
    response: requests.Response | None,
    last_error: Exception | None,
    attempted_models: list[str],
) -> InvokeError:
    """Translate gateway HTTP or transport failures into Dify InvokeError subclasses."""
    tried = ", ".join(attempted_models) if attempted_models else "none"
    if response is None:
        err_name = type(last_error).__name__ if last_error is not None else "NetworkError"
        return InvokeConnectionError(
            f"Could not connect to X-APIKEY gateway ({err_name}). Attempted: {tried}."
        )

    with response:
        status = response.status_code
        code, message, req_id = extract_error_details(response)

    detail = ": ".join(part for part in (code, message) if part) or f"HTTP {status}"
    summary = f"X-APIKEY answered {status} ({detail}), request ID {req_id or 'n/a'}. Attempted: {tried}."

    if status in (401, 403):
        return InvokeAuthorizationError(summary)
    if status == 429:
        return InvokeRateLimitError(summary)
    if status >= 500:
        return InvokeServerUnavailableError(summary)
    return InvokeBadRequestError(summary)
