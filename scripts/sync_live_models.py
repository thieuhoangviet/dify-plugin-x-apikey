#!/usr/bin/env python3
"""Sync live X-APIKEY LLM and embedding models from x-apikey.com public JSON endpoints.

Idempotent: only rewrites files when the normalized model catalog or exchange rate changes.
Enforces Option A policy compliance (0/45 banned promotional/trial phrases).
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
import urllib.request
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
PRICING_URL = "https://x-apikey.com/api/pricing"
STATUS_URL = "https://x-apikey.com/api/status"

LLM_DIR = ROOT / "models" / "llm"
EMBEDDING_DIR = ROOT / "models" / "text_embedding"
CATALOG_META_PATH = ROOT / "models" / "catalog_meta.json"
README_PATH = ROOT / "README.md"

CATALOG_START_MARKER = "<!-- LIVE_XAPIKEY_CATALOG_START -->"
CATALOG_END_MARKER = "<!-- LIVE_XAPIKEY_CATALOG_END -->"

PREFERRED_LLM_ORDER = [
    "deepseek-v4.1-flash-1017",
    "gpt-6.2-sol",
    "gpt-6.2-astra",
    "gpt-6-luna",
    "gpt-6.1-terra",
    "gpt-6.1-sol",
    "gpt-6-astra",
    "glm-5.3-flash",
    "qwen3.8-flash",
    "minimax-m3.1-flash",
    "hy4-flash",
]

PREFERRED_EMBEDDING_ORDER = [
    "text-embedding-3-small",
    "text-embedding-3-large",
]

BANNED_PHRASES = (
    "key chạy thử", "key dùng thử", "key test", "credit test", "test miễn phí",
    "credit miễn phí", "key miễn phí", "dùng thử", "chạy thử", "tặng key",
    "tặng credit", "cấp key thử", "gói dùng thử", "tài khoản dùng thử",
    "free trial", "free test", "free key", "free api key", "free sandbox",
    "sandbox key", "test key", "trial key", "free credit", "free credits",
    "test credit", "test credits", "preloaded key", "preloaded sandbox",
    "preloaded test", "trial account", "trial seat", "free starter",
    "test thử", "xài thử", "trải nghiệm miễn phí", "trải nghiệm thử",
    "dùng miễn phí", "tài khoản test", "gói test", "mã test",
    "try it free", "try for free", "try us free", "demo key", "demo account",
)


def assert_policy_clean(text: str, label: str = "") -> None:
    normalized = unicodedata.normalize("NFC", text).replace("Đ", "đ").lower()
    hits = []
    sep_pat = r"[\s\-_/.+|\\,:;~·•]+"
    for phrase in BANNED_PHRASES:
        tokens = [re.escape(tok) for tok in re.split(sep_pat, phrase.lower()) if tok]
        pat = rf"(?<![^\W_]){sep_pat.join(tokens)}(?![^\W_])"
        if re.search(pat, normalized, flags=re.IGNORECASE | re.UNICODE):
            hits.append(phrase)
    if hits:
        ctx = f" in {label}" if label else ""
        raise ValueError(f"Policy violation{ctx}: found {len(hits)} banned phrase(s): {hits}")


def fetch_json(url: str, retries: int = 3, timeout: float = 35.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; dify-plugin-x-apikey-sync/1.0)",
            "Accept": "application/json",
        },
    )
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                import time
                time.sleep(1.5 * (attempt + 1))
    assert last_err is not None
    raise last_err


def format_display_label(model_id: str) -> str:
    replacements = {
        "gpt": "GPT",
        "glm": "GLM",
        "hy4": "HY4",
        "qwen": "Qwen",
        "deepseek": "DeepSeek",
        "minimax": "MiniMax",
        "astra": "Astra",
        "luna": "Luna",
        "sol": "Sol",
        "terra": "Terra",
        "flash": "Flash",
        "large": "Large",
        "small": "Small",
        "text": "Text",
        "embedding": "Embedding",
    }
    parts = model_id.split("-")
    formatted: list[str] = []
    for part in parts:
        lower = part.lower()
        if lower in replacements:
            formatted.append(replacements[lower])
        elif lower.startswith("qwen"):
            formatted.append("Qwen" + lower[4:])
        elif lower.startswith("hy"):
            formatted.append("HY" + lower[2:])
        else:
            formatted.append(part)
    return " ".join(formatted)


def format_usd(amount: float | int | None) -> str:
    if not amount:
        return "0"
    dec = Decimal(str(amount)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    text = format(dec, "f").rstrip("0").rstrip(".")
    return text or "0"


def resolve_usd_and_vnd(
    entry: dict[str, Any],
    usd_key: str,
    vnd_key: str,
    exchange_rate: int,
) -> tuple[str, int]:
    raw_usd = entry.get(usd_key)
    raw_vnd = entry.get(vnd_key)
    if raw_usd is not None:
        usd_str = format_usd(raw_usd)
        vnd_int = int(round(float(raw_vnd))) if raw_vnd is not None else int(round(float(raw_usd) * exchange_rate))
        return usd_str, vnd_int
    if raw_vnd is not None:
        return vnd_per_million_to_usd(raw_vnd, exchange_rate), int(round(float(raw_vnd)))
    return "0", 0


def vnd_per_million_to_usd(vnd_amount: float | int | None, exchange_rate: int) -> str:
    if not vnd_amount:
        return "0"
    dec = (Decimal(str(vnd_amount)) / Decimal(str(exchange_rate))).quantize(
        Decimal("0.0001"),
        rounding=ROUND_HALF_UP,
    )
    text = format(dec, "f").rstrip("0").rstrip(".")
    return text or "0"


def order_models(model_names: list[str], preferred: list[str]) -> list[str]:
    rank = {name: idx for idx, name in enumerate(preferred)}
    return sorted(model_names, key=lambda name: (rank.get(name, len(preferred)), name))


def build_llm_entity(
    entry: dict[str, Any],
    all_llm_names: list[str],
    exchange_rate: int,
) -> dict[str, Any]:
    model_id = str(entry["model_name"])
    context_size = int(entry.get("context_length") or 128000)
    max_output = min(65536, max(8192, context_size // 16))
    fallback_options = [name for name in all_llm_names if name != model_id]

    input_usd, _ = resolve_usd_and_vnd(entry, "input_usd_per_million", "input_vnd_per_million", exchange_rate)
    output_usd, _ = resolve_usd_and_vnd(entry, "output_usd_per_million", "output_vnd_per_million", exchange_rate)

    return {
        "model": model_id,
        "label": {"en_US": format_display_label(model_id)},
        "model_type": "llm",
        "features": [
            "agent-thought",
            "tool-call",
            "multi-tool-call",
            "stream-tool-call",
            "structured-output",
        ],
        "model_properties": {
            "mode": "chat",
            "context_size": context_size,
        },
        "parameter_rules": [
            {"name": "temperature", "use_template": "temperature"},
            {"name": "top_p", "use_template": "top_p"},
            {
                "name": "max_tokens",
                "use_template": "max_tokens",
                "default": min(4096, max_output),
                "min": 1,
                "max": max_output,
            },
            {
                "name": "response_format",
                "label": {"en_US": "Response format"},
                "type": "string",
                "help": {"en_US": "Choose text, json_object, or json_schema."},
                "required": False,
                "options": ["text", "json_object", "json_schema"],
            },
            {"name": "json_schema", "use_template": "json_schema"},
            {
                "name": "fallback_model",
                "label": {"en_US": "Fallback model"},
                "type": "string",
                "help": {
                    "en_US": (
                        "Optional secondary X-APIKEY model tried if the primary model fails "
                        "with 429 or 5xx before streaming begins."
                    )
                },
                "required": False,
                "options": fallback_options,
            },
            {
                "name": "max_retries",
                "label": {"en_US": "Max retries"},
                "type": "int",
                "help": {
                    "en_US": (
                        "Retries per model on 429, 5xx, or connection errors before failing over "
                        "or raising an error."
                    )
                },
                "required": False,
                "default": 1,
                "min": 0,
                "max": 3,
            },
        ],
        "pricing": {
            "input": input_usd,
            "output": output_usd,
            "unit": "0.000001",
            "currency": "USD",
        },
    }


def build_embedding_entity(entry: dict[str, Any], exchange_rate: int) -> dict[str, Any]:
    model_id = str(entry["model_name"])
    context_size = int(entry.get("context_length") or 8192)
    input_usd, _ = resolve_usd_and_vnd(entry, "input_usd_per_million", "input_vnd_per_million", exchange_rate)

    return {
        "model": model_id,
        "label": {"en_US": format_display_label(model_id)},
        "model_type": "text-embedding",
        "model_properties": {
            "context_size": context_size,
            "max_chunks": 16,
        },
        "pricing": {
            "input": input_usd,
            "unit": "0.000001",
            "currency": "USD",
        },
    }


def dump_yaml(data: Any) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=False)


def write_if_changed(path: Path, content: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        return False
    path.write_text(content, encoding="utf-8", newline="\n")
    return True


def render_readme_catalog(
    llm_entries: list[dict[str, Any]],
    embedding_entries: list[dict[str, Any]],
    exchange_rate: int,
) -> str:
    lines = [
        f"**Gateway Base URL:** `https://api.x-apikey.com/v1` · **Exchange Reference:** `1 credit = 1,000 VND` · `1 USD ≈ {exchange_rate:,} VND`  ",
        "**Billing Model:** Self-serve Pay-As-You-Go starting from ~$1 USD (`1 credit = 1,000 VND`), no monthly lock-in, 100% auto-refund on upstream error.  ",
        "**Daily Free Token:** Daily check-in at https://x-apikey.com/free-token unlocks quota for `deepseek-v4.1-flash-1017` & `hy4-flash` (100 requests/day, 3,000,000 tokens/model/day, resets 00:00 UTC+7; invite bonus +50 requests and +2,000,000 tokens per successful invite).",
        "",
        f"### Predefined LLM Models ({len(llm_entries)})",
        "",
        "| Model ID | Context | Input ($/1M) | Output ($/1M) | Cache Read ($/1M) | Input (VND/1M) | Output (VND/1M) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for e in llm_entries:
        ctx = f"{int(e.get('context_length') or 0):,}"
        in_usd, in_vnd_num = resolve_usd_and_vnd(e, "input_usd_per_million", "input_vnd_per_million", exchange_rate)
        out_usd, out_vnd_num = resolve_usd_and_vnd(e, "output_usd_per_million", "output_vnd_per_million", exchange_rate)
        cache_usd, _ = resolve_usd_and_vnd(e, "cache_read_usd_per_million", "cache_read_vnd_per_million", exchange_rate)
        in_vnd = f"{in_vnd_num:,}"
        out_vnd = f"{out_vnd_num:,}"
        lines.append(f"| `{e['model_name']}` | {ctx} | ${in_usd} | ${out_usd} | ${cache_usd} | {in_vnd} | {out_vnd} |")

    lines.extend(
        [
            "",
            f"### Predefined Text Embedding Models ({len(embedding_entries)})",
            "",
            "| Model ID | Context | Input ($/1M) | Input (VND/1M) |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )
    for e in embedding_entries:
        ctx = f"{int(e.get('context_length') or 0):,}"
        in_usd, in_vnd_num = resolve_usd_and_vnd(e, "input_usd_per_million", "input_vnd_per_million", exchange_rate)
        in_vnd = f"{in_vnd_num:,}"
        lines.append(f"| `{e['model_name']}` | {ctx} | ${in_usd} | {in_vnd} |")

    return "\n".join(lines)


def sync_from_payloads(pricing_data: dict[str, Any], status_data: dict[str, Any]) -> bool:
    raw_rate = float(
        (status_data.get("data") or {}).get("usd_exchange_rate")
        or (status_data.get("data") or {}).get("price")
        or 26000
    )
    exchange_rate = int(raw_rate) if raw_rate > 100 else 26000
    raw_models = [item for item in (pricing_data.get("data") or []) if isinstance(item, dict) and item.get("model_name")]

    by_name = {str(item["model_name"]): item for item in raw_models}
    llm_names = order_models(
        [
            name
            for name, item in by_name.items()
            if str(item.get("modality") or "").lower() == "chat"
            or str(item.get("model_type") or "").lower() == "text"
        ],
        PREFERRED_LLM_ORDER,
    )
    embedding_names = order_models(
        [
            name
            for name, item in by_name.items()
            if str(item.get("modality") or "").lower() == "embedding"
            or str(item.get("model_type") or "").lower() == "embedding"
        ],
        PREFERRED_EMBEDDING_ORDER,
    )

    changed = False

    # Sync LLM YAML files
    desired_llm_files = {f"{name}.yaml" for name in llm_names}
    for existing in LLM_DIR.glob("*.yaml"):
        if existing.name != "_position.yaml" and existing.name not in desired_llm_files:
            existing.unlink()
            changed = True

    for name in llm_names:
        entity = build_llm_entity(by_name[name], llm_names, exchange_rate)
        yaml_text = dump_yaml(entity)
        assert_policy_clean(yaml_text, f"models/llm/{name}.yaml")
        if write_if_changed(LLM_DIR / f"{name}.yaml", yaml_text):
            changed = True

    if write_if_changed(LLM_DIR / "_position.yaml", dump_yaml(llm_names)):
        changed = True

    # Sync Text Embedding YAML files
    desired_emb_files = {f"{name}.yaml" for name in embedding_names}
    for existing in EMBEDDING_DIR.glob("*.yaml"):
        if existing.name != "_position.yaml" and existing.name not in desired_emb_files:
            existing.unlink()
            changed = True

    for name in embedding_names:
        entity = build_embedding_entity(by_name[name], exchange_rate)
        yaml_text = dump_yaml(entity)
        assert_policy_clean(yaml_text, f"models/text_embedding/{name}.yaml")
        if write_if_changed(EMBEDDING_DIR / f"{name}.yaml", yaml_text):
            changed = True

    if write_if_changed(EMBEDDING_DIR / "_position.yaml", dump_yaml(embedding_names)):
        changed = True

    # Sync models/catalog_meta.json (no volatile timestamps -> idempotent)
    catalog_meta = {
        "gateway_base_url": "https://api.x-apikey.com/v1",
        "usd_exchange_rate": exchange_rate,
        "credit_vnd": 1000,
        "models": {
            name: {
                "modality": str(item.get("modality") or ""),
                "model_type": str(item.get("model_type") or ""),
                "context_length": int(item.get("context_length") or 0),
                "input_usd_per_million": item.get("input_usd_per_million"),
                "output_usd_per_million": item.get("output_usd_per_million"),
                "cache_read_usd_per_million": item.get("cache_read_usd_per_million"),
                "cache_write_usd_per_million": item.get("cache_write_usd_per_million"),
                "input_vnd_per_million": resolve_usd_and_vnd(item, "input_usd_per_million", "input_vnd_per_million", exchange_rate)[1],
                "output_vnd_per_million": resolve_usd_and_vnd(item, "output_usd_per_million", "output_vnd_per_million", exchange_rate)[1],
                "cache_read_vnd_per_million": resolve_usd_and_vnd(item, "cache_read_usd_per_million", "cache_read_vnd_per_million", exchange_rate)[1],
                "cache_write_vnd_per_million": item.get("cache_write_vnd_per_million"),
                "supported_endpoints": item.get("supported_endpoints") or [],
            }
            for name, item in sorted(by_name.items())
        },
    }
    meta_text = json.dumps(catalog_meta, indent=2, ensure_ascii=False) + "\n"
    assert_policy_clean(meta_text, "models/catalog_meta.json")
    if write_if_changed(CATALOG_META_PATH, meta_text):
        changed = True

    # Sync README live block if markers exist
    if README_PATH.is_file():
        readme = README_PATH.read_text(encoding="utf-8")
        if CATALOG_START_MARKER in readme and CATALOG_END_MARKER in readme:
            block = render_readme_catalog(
                [by_name[n] for n in llm_names],
                [by_name[n] for n in embedding_names],
                exchange_rate,
            )
            replacement = f"{CATALOG_START_MARKER}\n{block}\n{CATALOG_END_MARKER}"
            updated_readme = re.sub(
                rf"{re.escape(CATALOG_START_MARKER)}.*?{re.escape(CATALOG_END_MARKER)}",
                replacement,
                readme,
                flags=re.DOTALL,
            )
            assert_policy_clean(updated_readme, "README.md")
            if write_if_changed(README_PATH, updated_readme):
                changed = True

    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync live X-APIKEY models and pricing.")
    parser.add_argument("--pricing-file", type=Path, help="Optional local pricing JSON file")
    parser.add_argument("--status-file", type=Path, help="Optional local status JSON file")
    args = parser.parse_args()

    pricing = (
        json.loads(args.pricing_file.read_text(encoding="utf-8"))
        if args.pricing_file
        else fetch_json(PRICING_URL)
    )
    status = (
        json.loads(args.status_file.read_text(encoding="utf-8"))
        if args.status_file
        else fetch_json(STATUS_URL)
    )

    changed = sync_from_payloads(pricing, status)
    print("Catalog updated." if changed else "Catalog already up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
