"""X-APIKEY OpenAI-compatible text embedding model implementation."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from dify_plugin import OAICompatEmbeddingModel
from dify_plugin.entities import I18nObject
from dify_plugin.entities.model import (
    AIModelEntity,
    EmbeddingInputType,
    FetchFrom,
    ModelPropertyKey,
    ModelType,
)
from dify_plugin.entities.model.text_embedding import TextEmbeddingResult

from models.gateway import pin_gateway_credentials, verify_model_available
from models.metering import load_catalog_meta

DEFAULT_EMBEDDING_CONTEXT_SIZE = 8192
DEFAULT_EMBEDDING_MAX_CHUNKS = 16


def _positive_int(value: Any, default: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


class XApikeyTextEmbeddingModel(OAICompatEmbeddingModel):
    """OpenAI-compatible embedding provider pinned to X-APIKEY's gateway."""

    def _invoke(
        self,
        model: str,
        credentials: dict,
        texts: list[str],
        user: str | None = None,
        input_type: EmbeddingInputType = EmbeddingInputType.DOCUMENT,
    ) -> TextEmbeddingResult:
        del user  # Omit end-user IDs from outbound requests for privacy.
        pinned = pin_gateway_credentials(credentials, default_mode="chat")
        return super()._invoke(
            model,
            pinned,
            texts,
            user=None,
            input_type=input_type,
        )

    def validate_credentials(self, model: str, credentials: dict) -> None:
        """Verify custom embedding model ID via GET /v1/models without spending tokens."""
        catalog = load_catalog_meta()
        catalog_models = catalog.get("models") if isinstance(catalog, Mapping) else None
        verify_model_available(
            model,
            str(credentials.get("api_key") or ""),
            expected_type="text-embedding",
            catalog_models=catalog_models if isinstance(catalog_models, Mapping) else None,
        )

    def get_customizable_model_schema(self, model: str, credentials: dict) -> AIModelEntity:
        context_size = _positive_int(credentials.get("context_size"), DEFAULT_EMBEDDING_CONTEXT_SIZE)
        return AIModelEntity(
            model=model,
            label=I18nObject(en_US=model),
            model_type=ModelType.TEXT_EMBEDDING,
            fetch_from=FetchFrom.CUSTOMIZABLE_MODEL,
            model_properties={
                ModelPropertyKey.CONTEXT_SIZE: context_size,
                ModelPropertyKey.MAX_CHUNKS: DEFAULT_EMBEDDING_MAX_CHUNKS,
            },
            parameter_rules=[],
            pricing=None,
        )
