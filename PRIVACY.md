# Privacy Policy

This plugin connects Dify to the X-APIKEY OpenAI-compatible API gateway at `https://api.x-apikey.com/v1` (dashboard and documentation at `https://x-apikey.com`).

## What User Data Is Sent

- **Inference payloads:** When invoking an LLM or text embedding model, the plugin sends your prompt messages (system, user, assistant, and tool results), attached images for vision-capable models, tool schemas, text inputs for embeddings, and model parameters over HTTPS to `https://api.x-apikey.com/v1/chat/completions` or `https://api.x-apikey.com/v1/embeddings`. If a request fails before streaming begins and retries or failover to a configured fallback model are enabled, the same payload is sent again to `https://api.x-apikey.com/v1`.
- **API key:** Your X-APIKEY API key is stored by Dify as a secret credential and transmitted solely in the `Authorization: Bearer` header to `api.x-apikey.com`.
- **Credential & model verification:** Validating provider or custom model credentials sends `GET https://api.x-apikey.com/v1/models` with your API key and no prompt content.
- **End-user identifiers:** The plugin omits Dify's end-user `user` field from outbound requests by default.

## What the Plugin Collects, Stores, or Logs

The plugin collects no user data of its own, stores no files or conversation history locally, writes no prompt or response logs, and sends no third-party analytics or telemetry. Outbound runtime requests go exclusively to the fixed host `api.x-apikey.com`.

## Third-Party Processing

Requests transmitted to `https://api.x-apikey.com/v1` are routed by X-APIKEY to upstream model providers according to the selected model and X-APIKEY's service terms (see `https://x-apikey.com`). Request metadata such as model name, token counts, and request IDs is used by the gateway for Pay-As-You-Go metering and automatic credit refunds on upstream failures.

## Contact

Repository: https://github.com/thieuhoangviet/dify-plugin-x-apikey  
Contact: 91253307+thieuhoangviet@users.noreply.github.com
