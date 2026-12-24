# LLM providers

OpenAnalyst talks to every model through one internal interface. Switching providers means changing configuration values, never code.

## Supported providers

| Id | Provider | API key | Custom base URL | Example model |
|---|---|---|---|---|
| `openai` | OpenAI | required | no | `gpt-4o-mini` |
| `anthropic` | Anthropic | required | no | `claude-haiku-4-5` |
| `gemini` | Google Gemini | required | no | `gemini-2.5-flash` |
| `mistral` | Mistral | required | no | `mistral-small-latest` |
| `groq` | Groq | required | no | `llama-3.1-8b-instant` |
| `openrouter` | OpenRouter | required | no | `openai/gpt-4o-mini` |
| `ollama` | Ollama (local) | not needed | yes, default `http://localhost:11434` | `llama3.1` |
| `openai_compatible` | Any OpenAI-compatible server (LM Studio, vLLM, llama.cpp) | optional | required | your model name |

## Where the key lives

- Browser mode (default): the key is sent with each request and never stored.
- Server mode (`KEY_STORAGE_MODE=server`): keys are encrypted before they reach the database. See `docs/decisions/0005-server-side-key-encryption.md`.

Check a connection without spending more than a few tokens:

```
POST /api/v1/providers/test
{"provider": "groq", "model": "llama-3.1-8b-instant", "api_key": "..."}
```

or use a saved configuration with `{"config_id": "..."}`. The answer is always HTTP 200 with `ok` and, on failure, an `error` object.

## Run everything locally

With Ollama no question, sample or result leaves your machine. **Settings → Local models** walks you through it: it checks that Ollama answers, suggests a model for the memory of the machine, gives you the download command, then tests and saves the model.

| Model | Download | Memory | Right answers in [our benchmark](benchmarks.md) |
|---|---|---|---|
| `qwen2.5-coder:1.5b` | 1.0 GB | 4 GB | 69% |
| `qwen2.5-coder:3b` | 1.9 GB | 8 GB | 77% |
| `qwen2.5-coder:7b` | 4.7 GB | 16 GB | 79% |

- Memory is what the machine should have in total, as a rough guide. A model that does not fit is swapped to disk, which is very slow and makes a laptop hot.
- The first question after a pause is slow, because Ollama loads the model again. `ollama stop <model>` frees the memory at once.
- If the backend runs in Docker, `localhost` is the container. Use `http://host.docker.internal:11434` and start Ollama with `OLLAMA_HOST=0.0.0.0`, on a network you trust: Ollama has no password.

## Error codes

| Code | Meaning | What to do |
|---|---|---|
| `invalid_api_key` | The provider rejected the key | Re-copy the key and check it is active |
| `quota_exceeded` | No credits or quota left on the account | Check billing, or use another key or provider |
| `rate_limited` | Too many requests right now | Wait a moment; normal requests retry automatically |
| `model_not_found` | The model name is wrong or not available to you | Check the spelling and your access; for Ollama run `ollama pull <model>` |
| `timeout` | No answer in time | Try again; local models may still be loading |
| `network_error` | The provider could not be reached | Check your connection, or that the local server is running and the base URL is right |
| `invalid_request` | The provider rejected the request | The model may not support it |
| `provider_error` | A problem on the provider's side | Try again shortly |

## Reliability

- Rate limits, provider 5xx errors and connection failures are retried with exponential backoff and jitter. A `Retry-After` hint is honoured, and the client gives up early when the wait would be longer than the maximum delay.
- Empty accounts (`quota_exceeded`), bad keys, missing models and invalid requests are never retried.
- Timeouts are enforced as a hard limit for a whole call and as an idle limit between streamed chunks. They are not retried by default.
- A streamed answer is retried only before the first chunk arrives, so output is never repeated.
- Cancelling a request stops the provider call and closes the provider connection.
- Tune retries with `LLM_MAX_RETRIES` (default 2) and `LLM_RETRY_BASE_DELAY_SECONDS` (default 1).

## Tests

The regular suite never calls a real provider. It uses mocked providers and a local fake HTTP provider, so it runs offline.

Live tests are opt-in. Enable them and give the providers you want to check:

```
RUN_LIVE_LLM_TESTS=1 \
LIVE_OPENAI_API_KEY=... \
LIVE_GROQ_API_KEY=... \
LIVE_OLLAMA_MODEL=llama3.1 \
python -m pytest tests/live -m live
```

| Provider | Variables |
|---|---|
| `openai`, `anthropic`, `gemini`, `mistral`, `groq`, `openrouter` | `LIVE_<ID>_API_KEY`, optional `LIVE_<ID>_MODEL` |
| `ollama` | `LIVE_OLLAMA_MODEL`, optional `LIVE_OLLAMA_BASE_URL` |
| `openai_compatible` | `LIVE_OPENAI_COMPATIBLE_BASE_URL`, `LIVE_OPENAI_COMPATIBLE_MODEL`, optional `LIVE_OPENAI_COMPATIBLE_API_KEY` |

Providers without credentials are skipped, and live tests use a few tokens each.
