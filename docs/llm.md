# Choosing the language model

The core calls an OpenAI-compatible API. The model is chosen only through environment variables
(see `.env.example`):

| Variable | Role |
|---|---|
| `BARAZA_LLM_BASE_URL` | API URL (LiteLLM, Ollama, vLLM, hosted provider) |
| `BARAZA_LLM_API_KEY` | API key (ignored by Ollama) |
| `BARAZA_LLM_MODEL` | Model name |
| `BARAZA_LLM_IS_EXTERNAL` | `true` if data leaves your infrastructure |

## Examples

```bash
# Local Ollama (docker compose "local" profile)
BARAZA_LLM_BASE_URL=http://ollama:11434/v1
BARAZA_LLM_MODEL=mistral

# LiteLLM gateway
BARAZA_LLM_BASE_URL=http://litellm:4000/v1
BARAZA_LLM_MODEL=mistral-large
BARAZA_LLM_IS_EXTERNAL=true
```

## Prompts

Prompts are versioned in `backend/src/baraza/prompts/<language>/`, one folder per output language.
The model must return JSON matching the `Minutes` schema (`backend/src/baraza/core/minutes.py`);
any invalid response is rejected.

## Model comparison

To be completed during the proof of concept, using the evaluation set (`eval/`).

## When the draft fails

The meeting page says what to fix, and the worker logs a `generation_failed` line with the kind of
failure (`code`), the provider's HTTP status and the configured model. The log never contains the
transcript, the prompt or the model's answer.

```bash
docker compose logs worker | grep generation_failed
```

| `code` | Meaning | What to do |
|---|---|---|
| `model_not_found` (HTTP 404) | The provider does not know `BARAZA_LLM_MODEL`: misspelled, or retired | List the names your key can use (below) and pick a current one |
| `auth_error` (401/403) | The key is refused | Check `BARAZA_LLM_API_KEY` |
| `quota_exceeded` (429) | Quota or rate limit reached | Wait, or change plan |
| `timeout`, `model_unreachable`, `server_error` | No usable answer | Check the service is running; these are retried automatically first |
| `output_truncated` | The answer was cut off | Raise `BARAZA_LLM_MAX_OUTPUT_TOKENS`, or use a model without long reasoning |
| `invalid_model_output` | No valid minutes after repair | Set `BARAZA_LLM_STRUCTURED_OUTPUT=json_object`, or try another model |

After changing `.env`, recreate the services so they read it, then press **Retry generation**:

```bash
docker compose up -d --force-recreate api worker
```

### Hosted models change names

Providers retire models: in December 2026 Google refused `gemini-2.5-flash` to new users, with a
404. To see the names your key can use (no meeting data is sent):

```bash
curl -s -H "Authorization: Bearer $BARAZA_LLM_API_KEY" "${BARAZA_LLM_BASE_URL%/}/models"
```

Prefer a fast, non-reasoning model for minutes. "Thinking" models (Gemini `*-latest`, for
example) spend part of `BARAZA_LLM_MAX_OUTPUT_TOKENS` on hidden reasoning, which can cut the
minutes off (`output_truncated`) and makes each draft much slower. `gemini-3.5-flash-lite` wrote
the fictional demo draft in about 8 seconds.
