"""Tests for XApikeyTextEmbeddingModel."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

import pytest
import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dify_plugin.entities.model import AIModelEntity, ModelPropertyKey, ModelType
from dify_plugin.errors.model import CredentialsValidateFailedError

from models.text_embedding.text_embedding import XApikeyTextEmbeddingModel

EMB_DIR = ROOT / "models" / "text_embedding"
EMBEDDINGS_URL = "https://api.x-apikey.com/v1/embeddings"


def load_embedding_schemas() -> list[dict]:
    return [
        yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted(EMB_DIR.glob("*.yaml"))
        if not path.name.startswith("_")
    ]


def make_embedding_model() -> XApikeyTextEmbeddingModel:
    entities = [
        AIModelEntity.model_validate({**item, "fetch_from": "predefined-model"})
        for item in load_embedding_schemas()
    ]
    return XApikeyTextEmbeddingModel(entities)


def make_json_response(status_code: int, payload: dict) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp._content = json.dumps(payload).encode("utf-8")
    resp._content_consumed = True
    return resp


def test_embedding_invoke_pins_gateway_and_omits_user():
    model = make_embedding_model()
    resp = make_json_response(
        200,
        {
            "object": "list",
            "model": "text-embedding-3-small",
            "data": [
                {"object": "embedding", "index": 0, "embedding": [0.1, 0.2, 0.3]},
                {"object": "embedding", "index": 1, "embedding": [0.4, 0.5, 0.6]},
            ],
            "usage": {"prompt_tokens": 8, "total_tokens": 8},
        },
    )
    with (
        mock.patch.object(model, "_get_num_tokens_by_gpt2", return_value=2),
        mock.patch("requests.post", return_value=resp) as post_mock,
    ):
        result = model._invoke(
            "text-embedding-3-small",
            {"api_key": "k"},
            ["hello", "world"],
            user="end-user-id",
        )

    assert post_mock.call_args.args[0] == EMBEDDINGS_URL
    sent = json.loads(post_mock.call_args.kwargs["data"])
    assert sent["model"] == "text-embedding-3-small"
    assert "user" not in sent
    assert len(result.embeddings) == 2
    assert result.usage.total_tokens == 8


def test_embedding_validate_credentials_uses_free_models_endpoint():
    model = make_embedding_model()
    ok_resp = make_json_response(200, {"data": [{"id": "text-embedding-3-small"}]})
    with mock.patch("requests.get", return_value=ok_resp):
        model.validate_credentials("text-embedding-3-small", {"api_key": "k"})

    wrong_type_resp = make_json_response(200, {"data": [{"id": "gpt-6.2-sol"}]})
    with mock.patch("requests.get", return_value=wrong_type_resp):
        with pytest.raises(CredentialsValidateFailedError, match="classified as 'llm'"):
            model.validate_credentials("gpt-6.2-sol", {"api_key": "k"})


def test_embedding_customizable_schema_and_predefined_files():
    model = make_embedding_model()
    custom = model.get_customizable_model_schema("custom-embed", {"context_size": "4096"})
    assert custom.model_type == ModelType.TEXT_EMBEDDING
    assert custom.model_properties[ModelPropertyKey.CONTEXT_SIZE] == 4096

    schemas = load_embedding_schemas()
    position = yaml.safe_load((EMB_DIR / "_position.yaml").read_text(encoding="utf-8"))
    assert len(schemas) == 2
    assert sorted(position) == sorted(item["model"] for item in schemas)
