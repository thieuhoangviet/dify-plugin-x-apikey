"""Bounded retry and optional fallback-model failover before stream consumption."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import requests

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
FAILOVER_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
BACKOFF_SECONDS = (1.0, 2.0, 4.0)
DEFAULT_MAX_RETRIES = 1
MAX_RETRIES_CAP = 3
MAX_TOTAL_BACKOFF_SECONDS = 12.0


@dataclass
class AttemptRecord:
    model: str
    status_code: int | None
    waited_seconds: float = 0.0
    error_type: str | None = None


@dataclass
class FailoverOutcome:
    response: requests.Response | None
    model_used: str
    attempts: list[AttemptRecord] = field(default_factory=list)
    last_error: Exception | None = None

    @property
    def attempted_models(self) -> list[str]:
        return [
            f"{rec.model} ({rec.status_code if rec.status_code is not None else rec.error_type or 'error'})"
            for rec in self.attempts
        ]


def clamp_retries(value: object) -> int:
    """Normalize max_retries into [0, MAX_RETRIES_CAP]."""
    if isinstance(value, bool):
        return DEFAULT_MAX_RETRIES
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return DEFAULT_MAX_RETRIES
    return max(0, min(parsed, MAX_RETRIES_CAP))


def parse_retry_after(header_value: str | None) -> float | None:
    """Parse numeric Retry-After header seconds, ignoring invalid/negative values."""
    if not header_value:
        return None
    try:
        delay = float(header_value.strip())
    except ValueError:
        return None
    return delay if delay >= 0 else None


def build_candidate_models(primary_model: str, fallback_model: str | None = None) -> list[str]:
    """Return ordered deduplicated model list [primary] or [primary, fallback]."""
    candidates = [primary_model.strip()]
    if isinstance(fallback_model, str):
        fb = fallback_model.strip()
        if fb and fb != candidates[0]:
            candidates.append(fb)
    return candidates


def execute_with_failover(
    send_fn: Callable[[str], requests.Response],
    primary_model: str,
    *,
    fallback_model: str | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> FailoverOutcome:
    """Execute `send_fn(model)` with bounded retries and optional fallback failover.

    Only retries or fails over before any response payload is consumed:
    - Network/connection errors (`requests.RequestException`)
    - Retryable gateway statuses (`429`, `500`, `502`, `503`, `504`)
    Client/auth errors (`400`, `401`, `403`, `404`, `413`, `422`) return immediately.
    """
    candidates = build_candidate_models(primary_model, fallback_model)
    retry_limit = clamp_retries(max_retries)
    remaining_budget = MAX_TOTAL_BACKOFF_SECONDS
    outcome = FailoverOutcome(response=None, model_used=candidates[0])

    for candidate_idx, model_id in enumerate(candidates):
        has_next_candidate = candidate_idx < len(candidates) - 1
        attempt = 0

        while True:
            try:
                response = send_fn(model_id)
            except requests.RequestException as exc:
                outcome.last_error = exc
                outcome.response = None
                record = AttemptRecord(model=model_id, status_code=None, error_type=type(exc).__name__)
                outcome.attempts.append(record)

                if attempt < retry_limit:
                    wait = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
                    if wait <= remaining_budget:
                        sleep_fn(wait)
                        remaining_budget -= wait
                        record.waited_seconds = wait
                        attempt += 1
                        continue
                break

            status = response.status_code
            record = AttemptRecord(model=model_id, status_code=status)
            outcome.attempts.append(record)
            outcome.response = response
            outcome.model_used = model_id

            if status == 200:
                return outcome

            if status not in RETRYABLE_STATUS_CODES:
                return outcome

            if attempt < retry_limit:
                delay = parse_retry_after(response.headers.get("Retry-After"))
                if delay is None:
                    delay = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
                if delay <= remaining_budget:
                    response.close()
                    sleep_fn(delay)
                    remaining_budget -= delay
                    record.waited_seconds = delay
                    attempt += 1
                    continue

            if has_next_candidate and status in FAILOVER_STATUS_CODES:
                response.close()
            break

    return outcome
