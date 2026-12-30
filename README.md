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
- **Daily Free Token:** Daily check-in at **[https://x-apikey.com/free-token](https://x-apikey.com/free-token)** (solve Captcha) unlocks the daily free token quota for `deepseek-v4.1-flash-1017` and `hy4-flash` — **100 requests/day**, **3,000,000 tokens/model/day** (resets `00:00 UTC+7`); invite friends for `+50 requests` and `+2,000,000 tokens` per successful invite. Paste the auto-issued free-tier credential displayed on that page as your Dify provider credential (`https://api.x-apikey.com/v1`).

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
**Gateway Base URL:** `https://api.x-apikey.com/v1` · **Exchange Reference:** `1 credit = 1,000 VND` · `1 USD ≈ 26,000 VND`  
**Billing Model:** Self-serve Pay-As-You-Go starting from ~$1 USD (`1 credit = 1,000 VND`), no monthly lock-in, 100% auto-refund on upstream error.  
**Daily Free Token:** Daily check-in at https://x-apikey.com/free-token unlocks quota for `deepseek-v4.1-flash-1017` & `hy4-flash` (100 requests/day, 3,000,000 tokens/model/day, resets 00:00 UTC+7; invite bonus +50 requests and +2,000,000 tokens per successful invite).

### Predefined LLM Models (27)

| Model ID | Context | Input ($/1M) | Output ($/1M) | Cache Read ($/1M) | Input (VND/1M) | Output (VND/1M) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `deepseek-v4.1-flash-1017` | 1,048,576 | $0.03 | $0.12 | $0.0006 | 780 | 3,120 |
| `gpt-6.2-sol` | 1,048,576 | $0.12 | $0.6 | $0.006 | 3,120 | 15,600 |
| `gpt-6.2-astra` | 1,048,576 | $0.32 | $1.6 | $0.016 | 8,320 | 41,600 |
| `gpt-6-luna` | 1,048,576 | $0.02 | $0.1 | $0.002 | 520 | 2,600 |
| `gpt-6.1-terra` | 1,048,576 | $0.06 | $0.3 | $0.003 | 1,560 | 7,800 |
| `gpt-6.1-sol` | 1,048,576 | $0.12 | $0.6 | $0.006 | 3,120 | 15,600 |
| `gpt-6-astra` | 1,048,576 | $0.4 | $2 | $0.04 | 10,400 | 52,000 |
| `glm-5.3-flash` | 1,048,576 | $0.045 | $0.18 | $0.009 | 1,170 | 4,680 |
| `qwen3.8-flash` | 1,048,576 | $0.096 | $0.282 | $0.0096 | 2,496 | 7,332 |
| `minimax-m3.1-flash` | 1,048,576 | $0.045 | $0.18 | $0.0045 | 1,170 | 4,680 |
| `deepseek-v4-pro` | 1,048,576 | $0.33 | $0.99 | $0.011 | 8,580 | 25,740 |
| `deepseek-v4-pro-0813` | 1,048,576 | $0.33 | $0.99 | $0.011 | 8,580 | 25,740 |
| `deepseek-v4.1-flash-1214` | 1,048,576 | $0.03 | $0.12 | $0.0006 | 780 | 3,120 |
| `deepseek-v4.1-flash-1214-jb` | 1,048,576 | $0.036 | $0.144 | $0.0007 | 936 | 3,744 |
| `deepseek-v4.1-flash-1214-uncensored` | 1,048,576 | $0.3 | $1.2 | $0.006 | 7,800 | 31,200 |
| `deepseek-v4.1-flash-uncensored` | 1,048,576 | $0.44 | $1.32 | $0.014 | 11,440 | 34,320 |
| `glm-5.3` | 1,048,576 | $0.28 | $0.88 | $0.052 | 7,280 | 22,880 |
| `glm-5.3-flash-jb` | 1,048,576 | $0.045 | $0.18 | $0.009 | 1,170 | 4,680 |
| `glm-5.4` | 1,048,576 | $0.35 | $1.1 | $0.065 | 9,100 | 28,600 |
| `glm-5.4-jb` | 1,048,576 | $0.35 | $1.1 | $0.065 | 9,100 | 28,600 |
| `gpt-6.1-sol-jb` | 1,048,576 | $0.13 | $0.65 | $0.0065 | 3,380 | 16,900 |
| `gpt-6.3-astra` | 1,048,576 | $0.32 | $1.6 | $0.016 | 8,320 | 41,600 |
| `gpt-6.3-astra-jb` | 1,048,576 | $0.35 | $1.76 | $0.0176 | 9,100 | 45,760 |
| `kimi-k3.1-pro` | 1,048,576 | $0.6 | $3 | $0.06 | 15,600 | 78,000 |
| `kimi-k3.2-flash` | 1,048,576 | $0.09 | $0.36 | $0.0018 | 2,340 | 9,360 |
| `minimax-m4` | 1,048,576 | $0.32 | $1.24 | $0.02 | 8,320 | 32,240 |
| `qwen4-max` | 1,048,576 | $0.45 | $1.35 | $0.0225 | 11,700 | 35,100 |

### Predefined Text Embedding Models (2)

| Model ID | Context | Input ($/1M) | Input (VND/1M) |
| :--- | ---: | ---: | ---: |
| `text-embedding-3-small` | 8,192 | $0.02 | 520 |
| `text-embedding-3-large` | 8,192 | $0.13 | 3,380 |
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
