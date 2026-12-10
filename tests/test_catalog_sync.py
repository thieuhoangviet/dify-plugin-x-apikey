"""Tests for catalog sync idempotency and Option A policy compliance."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.sync_live_models import assert_policy_clean, sync_from_payloads


def test_policy_guard_across_repository_text_files():
    for ext in ("*.md", "*.yaml", "*.yml", "*.json", "*.py"):
        for file_path in ROOT.rglob(ext):
            if any(part in {".git", ".venv", "venv", "__pycache__", ".pytest_cache"} for part in file_path.parts):
                continue
            if file_path.resolve() == (ROOT / "scripts" / "sync_live_models.py").resolve():
                continue
            content = file_path.read_text(encoding="utf-8")
            assert_policy_clean(content, str(file_path.relative_to(ROOT)))


def test_sync_from_payloads_is_idempotent():
    meta = json.loads((ROOT / "models" / "catalog_meta.json").read_text(encoding="utf-8"))
    pricing_data = {
        "data": [
            {
                "model_name": name,
                **info,
            }
            for name, info in meta["models"].items()
        ]
    }
    status_data = {"data": {"usd_exchange_rate": meta["usd_exchange_rate"]}}
    assert sync_from_payloads(pricing_data, status_data) is False
