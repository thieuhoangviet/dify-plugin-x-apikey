# X-APIKEY Model Provider for Dify

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Sync Live X-APIKEY Models](https://github.com/thieuhoangviet/dify-plugin-x-apikey/actions/workflows/sync-live-models.yml/badge.svg)](https://github.com/thieuhoangviet/dify-plugin-x-apikey/actions/workflows/sync-live-models.yml)

Official Dify Model Provider plugin for **[X-APIKEY (`https://x-apikey.com`)](https://x-apikey.com)** — connect Dify Chatflows, Workflows, Agents, and Knowledge Base RAG pipelines to unified OpenAI-compatible **LLMs** and **Text Embedding** models using one API key.

- **Source Repository:** https://github.com/thieuhoangviet/dify-plugin-x-apikey
- **Gateway Base URL:** `https://api.x-apikey.com/v1`
- **Dashboard & API Keys:** https://x-apikey.com

---

## Key Capabilities

- **Unified LLM & Embedding Support:** Pre-configured with all active X-APIKEY chat LLMs (1M-token context models across DeepSeek, GPT-6.x, GLM, Qwen, MiniMax, and HY4) and OpenAI-compatible text embedding models (`text-embedding-3-small`, `text-embedding-3-large`), plus custom model ID support.
- **Fallback Model Failover:** Optional per-request `fallback_model` parameter automatically fails over to a secondary X-APIKEY model if the primary model returns `429` or `5xx` before any stream bytes reach Dify.
- **Bounded Retries:** Configurable `max_retries` (0–3, default `1`) with `Retry-After` support and bounded exponential backoff (`1s`, `2s`, `4s`) for transient rate limits or connection errors.
- **Cache-Aware USD Metering:** Computes `LLMUsage.total_price` in USD using live VND/USD rates and discounted cached-read pricing when `prompt_tokens_details.cached_tokens` is returned.
- **Zero-Cost Credential Verification:** Provider and custom model validation calls `GET https://api.x-apikey.com/v1/models` with zero token spend and refuses mismatched model modalities (such as image or decision models).

---

## Setup & Connection Requirements

### 1. Required APIs & Credentials

- An active X-APIKEY API key from **[https://x-apikey.com](https://x-apikey.com)** (Self-serve Pay-As-You-Go starting from `~$1 USD`, `1 credit = 1,000 VND`, no monthly lock-in, 100% auto-refund on upstream error).
- Outbound HTTPS access from your Dify plugin runtime to `https://api.x-apikey.com/v1`.

### 2. Installation & Configuration in Dify

1. Install **X-APIKEY** from the Dify Marketplace (or upload the `.difypkg` release package).
2. Open **Settings → Model Provider → X-APIKEY → Setup**.
3. Paste your X-APIKEY API key and save. Dify validates your key via `GET https://api.x-apikey.com/v1/models`.
4. (Optional) Click **Add Model** to register any newly released X-APIKEY model ID as a custom LLM or text embedding model.

---

## Usage Instructions

### Chatflows, Agents & Workflows (LLM)

Select any predefined X-APIKEY LLM model in an LLM or Agent node. Supported features include:

- **Tool / Function Calling** & **Multi-Tool Calling**
- **Structured Output** (`text`, `json_object`, `json_schema`)
- **Streaming & Non-Streaming Responses**
- **Resilience Parameters:**
  - `fallback_model` *(optional)* — secondary X-APIKEY model used if the primary model fails before streaming starts.
  - `max_retries` *(default `1`, range `0–3`)* — retries per model before failing over.

### Knowledge Base & RAG (Text Embeddings)

Select `text-embedding-3-small` or `text-embedding-3-large` in your Dify Knowledge Base or Retrieval settings to generate embeddings via `POST https://api.x-apikey.com/v1/embeddings`.

---

## Live Model & Pricing Catalog

<!-- LIVE_XAPIKEY_CATALOG_START -->
**Live Sync (UTC):** `2026-12-10T03:25:07Z` · **Gateway Base URL:** `https://api.x-apikey.com/v1`  
**Billing Policy:** Self-serve Pay-As-You-Go starting from ~$1 USD (1 credit = 1,000 VND), no monthly lock-in, 100% auto-refund on upstream failure.  
**Exchange Reference:** `1 credit = 1,000 VND` · `1 USD ≈ 26,000 VND`

### Active Token-Metered Models (Chat / Embedding / Decision)

| Model ID | Category | Vendor | Context | Input ($/1M) | Output ($/1M) | Cache Read ($/1M) | Input (VND/1M) | Output (VND/1M) |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `deepseek-v4.1-flash-1017` | chat | DeepSeek | 1,048,576 | $0.0144 | $0.0576 | $0.0048 | 374 | 1,498 |
| `glm-5.3-flash` | chat | Zhipu | 1,048,576 | $0.0194 | $0.0972 | $0.0097 | 505 | 2,527 |
| `gpt-6-astra` | chat | OpenAI | 1,048,576 | $0.2700 | $1.3500 | $0.0675 | 7,020 | 35,100 |
| `gpt-6-luna` | chat | OpenAI | 1,048,576 | $0.0150 | $0.0750 | $0.0038 | 390 | 1,950 |
| `gpt-6.1-sol` | chat | OpenAI | 1,048,576 | $0.0900 | $0.4500 | $0.0225 | 2,340 | 11,700 |
| `gpt-6.1-terra` | chat | OpenAI | 1,048,576 | $0.0450 | $0.2250 | $0.0113 | 1,170 | 5,850 |
| `gpt-6.2-astra` | chat | OpenAI | 1,048,576 | $0.2250 | $1.1250 | $0.0563 | 5,850 | 29,250 |
| `gpt-6.2-sol` | chat | OpenAI | 1,048,576 | $0.0900 | $0.4500 | $0.0225 | 2,340 | 11,700 |
| `hy4-flash` | chat | Tencent | 1,048,576 | $0.0150 | $0.0900 | $0.0060 | 390 | 2,340 |
| `jev-1.13` | decision | Jev | 64,000 | $0.0420 | $0.0000 | $0.0000 | 1,092 | 0 |
| `jev-1.14` | decision | Jev | 64,000 | $0.0420 | $0.0000 | $0.0000 | 1,092 | 0 |
| `minimax-m3.1-flash` | chat | MiniMax | 1,048,576 | $0.0180 | $0.0900 | $0.0090 | 468 | 2,340 |
| `qwen3.8-flash` | chat | Alibaba | 1,048,576 | $0.0174 | $0.0870 | $0.0087 | 452 | 2,262 |
| `text-embedding-3-large` | embedding | OpenAI | 8,192 | $0.1000 | $0.0000 | $0.0000 | 2,600 | 0 |
| `text-embedding-3-small` | embedding | OpenAI | 8,192 | $0.0130 | $0.0000 | $0.0000 | 338 | 0 |

### Active Per-Request Image Models

| Model ID | Vendor | 4K | Price ($/req) | Price (VND/req) |
| :--- | :--- | :---: | ---: | ---: |
| `gpt-2.6-flare` | OpenAI | Standard | $0.0035 | 90 |
| `gpt-2.6-flare-4k` | OpenAI | Yes | $0.0073 | 190 |
| `gpt-2.6-sunburst` | OpenAI | Standard | $0.0042 | 110 |
| `gpt-2.6-sunburst-4k` | OpenAI | Yes | $0.0081 | 210 |

### Unified Multimodal Capabilities

- **Total Active Models:** `19` (Recommended low-cost chat: `deepseek-v4.1-flash-1017`, 4K image: `gpt-2.6-flare-4k`)
- **XVoice Studio (`studio` tier):** `6.32 VND/credit` at `https://x-apikey.com/api/xvoice/tts` — enabled: `dialogue`, `dubbing`, `history`, `isolator`, `ivc`, `pronunciation_dictionaries`, `sfx`, `sts`, `stt`, `stt_realtime`, `tts`, `voice_changer`, `voice_design`, `voices`
- **ComfyUI Cloud Proxy:** `https://api.x-apikey.com/v1/xcomfy` (`0` workflow bundles)
- **Digital Storefront:** `858` active SKUs across `37` categories
<!-- LIVE_XAPIKEY_CATALOG_END -->

To manually refresh the bundled model definitions from live `https://x-apikey.com/api/pricing` and `https://x-apikey.com/api/status`:

```bash
python scripts/sync_live_models.py
```

---

## Privacy & Security

See [PRIVACY.md](PRIVACY.md) for full details. The plugin transmits prompts, embeddings, and your API key exclusively over HTTPS to `https://api.x-apikey.com/v1`, omits Dify end-user IDs, and stores no logs or user data locally.

## License

MIT License — see [LICENSE](LICENSE).
