from collections.abc import Mapping

from dify_plugin import ModelProvider
from dify_plugin.errors.model import CredentialsValidateFailedError

from models.gateway import fetch_authorized_models, is_supported_model_entry


class XApikeyModelProvider(ModelProvider):
    """Dify ModelProvider implementation for the X-APIKEY unified gateway."""

    def validate_provider_credentials(self, credentials: Mapping) -> None:
        """Verify the API key against GET /v1/models without spending tokens."""
        api_key = str(credentials.get("api_key") or "").strip()
        models = fetch_authorized_models(api_key)
        if not any(is_supported_model_entry(entry) for entry in models):
            raise CredentialsValidateFailedError(
                "The API key is valid, but no active LLM or text embedding models are enabled for it."
            )
