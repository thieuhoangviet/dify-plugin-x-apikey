"""Cache-aware and failover-aware USD cost calculation for X-APIKEY responses."""

from __future__ import annotations

import codecs
import json
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import requests
from dify_plugin.entities.model.llm import LLMUsage

CATALOG_META_PATH = Path(__file__).resolve().parent / "catalog_meta.json"
DEFAULT_USD_EXCHANGE_RATE = Decimal("26000")
MILLION = Decimal("1000000")
PRICE_QUANTUM = Decimal("0.0000001")

_CATALOG_CACHE: dict[str, Any] | None = None


def load_catalog_meta(path: Path | None = None) -> dict[str, Any]:
    """Load bundled live-synced pricing metadata (read-only during inference)."""
    global _CATALOG_CACHE
    target = path or CATALOG_META_PATH
    if path is None and _CATALOG_CACHE is not None:
        return _CATALOG_CACHE

    if not target.is_file():
        return {"usd_exchange_rate": 26000, "models": {}}

    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"usd_exchange_rate": 26000, "models": {}}

    if not isinstance(data, dict):
        return {"usd_exchange_rate": 26000, "models": {}}

    if path is None:
        _CATALOG_CACHE = data
    return data


def _to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        dec = Decimal(str(value))
    except InvalidOperation:
        return None
    return dec if dec >= 0 else None


def compute_llm_cost_usd(
    model_id: str,
    usage_payload: Mapping[str, Any] | None,
    catalog: Mapping[str, Any] | None = None,
) -> Decimal | None:
    """Compute cache-aware request cost in USD from gateway usage and VND/1M rates.

    Accounts for `prompt_tokens_details.cached_tokens` when the upstream gateway
    reports cached prompt reads, as well as fallback model pricing when failover occurs.
    """
    if not isinstance(usage_payload, Mapping):
        return None

    meta = catalog if catalog is not None else load_catalog_meta()
    models = meta.get("models") if isinstance(meta, Mapping) else None
    if not isinstance(models, Mapping):
        return None

    model_info = models.get(model_id)
    if not isinstance(model_info, Mapping):
        return None

    rate_in = _to_decimal(model_info.get("input_vnd_per_million"))
    rate_out = _to_decimal(model_info.get("output_vnd_per_million"))
    if rate_in is None or rate_out is None:
        return None

    rate_cache_read = _to_decimal(model_info.get("cache_read_vnd_per_million"))
    if rate_cache_read is None:
        rate_cache_read = rate_in

    prompt_tokens = int(usage_payload.get("prompt_tokens") or 0)
    completion_tokens = int(usage_payload.get("completion_tokens") or 0)
    if prompt_tokens < 0 or completion_tokens < 0:
        return None

    details = usage_payload.get("prompt_tokens_details")
    cached_tokens = 0
    if isinstance(details, Mapping):
        raw_cached = details.get("cached_tokens")
        if isinstance(raw_cached, int) and not isinstance(raw_cached, bool) and raw_cached > 0:
            cached_tokens = min(raw_cached, prompt_tokens)

    uncached_prompt_tokens = prompt_tokens - cached_tokens

    exchange_rate = _to_decimal(meta.get("usd_exchange_rate")) or DEFAULT_USD_EXCHANGE_RATE
    if exchange_rate <= 0:
        exchange_rate = DEFAULT_USD_EXCHANGE_RATE

    vnd_total = (
        Decimal(uncached_prompt_tokens) * rate_in
        + Decimal(cached_tokens) * rate_cache_read
        + Decimal(completion_tokens) * rate_out
    ) / MILLION

    usd_total = (vnd_total / exchange_rate).quantize(PRICE_QUANTUM)
    return usd_total


def apply_cache_aware_cost(
    usage: LLMUsage | None,
    model_used: str,
    usage_payload: Mapping[str, Any] | None,
    catalog: Mapping[str, Any] | None = None,
) -> None:
    """Update `LLMUsage.total_price` when cache-aware or failover-aware pricing applies."""
    if usage is None:
        return
    computed = compute_llm_cost_usd(model_used, usage_payload, catalog=catalog)
    if computed is None:
        return
    usage.total_price = computed
    usage.currency = "USD"


class StreamUsageCapture:
    """Transparent SSE response wrapper that captures the latest `usage` object."""

    def __init__(self, response: requests.Response) -> None:
        self._response = response
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._buffer = ""
        self.usage_payload: dict[str, Any] | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._response, name)

    def __enter__(self) -> StreamUsageCapture:
        self._response.__enter__()
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self._response.__exit__(*exc_info)

    def iter_content(self, chunk_size: int | None = 512, decode_unicode: bool = False):
        for chunk in self._response.iter_content(chunk_size=chunk_size, decode_unicode=decode_unicode):
            self._consume(chunk)
            yield chunk
        self._consume(b"", final=True)

    def iter_lines(self, *args: Any, **kwargs: Any):
        for line in self._response.iter_lines(*args, **kwargs):
            text = line if isinstance(line, str) else line.decode("utf-8", "replace")
            self._inspect_event(text)
            yield line

    def _consume(self, chunk: bytes | str, *, final: bool = False) -> None:
        text = chunk if isinstance(chunk, str) else self._decoder.decode(chunk, final)
        self._buffer += text.replace("\r\n", "\n").replace("\r", "\n")
        *events, self._buffer = self._buffer.split("\n\n")
        if final and self._buffer:
            events.append(self._buffer)
            self._buffer = ""
        for event in events:
            self._inspect_event(event)

    def _inspect_event(self, event: str) -> None:
        if '"usage"' not in event:
            return
        data_lines = [
            line[5:].lstrip()
            for line in event.split("\n")
            if line.startswith("data:")
        ]
        payload = "\n".join(data_lines) if data_lines else event.strip()
        if not payload or payload == "[DONE]":
            return
        try:
            parsed = json.loads(payload)
        except ValueError:
            return
        if isinstance(parsed, dict) and isinstance(parsed.get("usage"), dict):
            self.usage_payload = {
                **(self.usage_payload or {}),
                **{k: v for k, v in parsed["usage"].items() if v is not None},
            }
