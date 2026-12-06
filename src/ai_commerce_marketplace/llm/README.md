# LLM layer

One interface for every model. Agents and the router depend on `LLMClient` and the neutral
types in `types.py`; they never import a provider module. Changing the model is a config change.

## Providers

| Name | Adapter | Notes |
|---|---|---|
| `gemini` | `gemini.py` | Google generateContent API. Default primary. |
| `groq` | `openai_compat.py` | OpenAI-compatible |
| `xai` (alias `grok`) | `openai_compat.py` | OpenAI-compatible |
| `openrouter` | `openai_compat.py` | OpenAI-compatible |
| `openai` (alias `gpt`) | `openai_compat.py` | OpenAI-compatible, with its own parameter names (see below) |
| `anthropic` (alias `claude`) | `anthropic.py` | Messages API |

Adding another OpenAI-compatible provider is one line in `PROVIDERS` (`factory.py`).

## Configuration (`.env`)

```
LLM_PROVIDERS=gemini,openai,groq   # ordered: first = primary, the rest = fallbacks
GEMINI_API_KEY=...
OPENAI_API_KEY=...
GROQ_API_KEY=...
OPENROUTER_API_KEY=...
LLM_MODELS={"gemini": "gemini-3-flash-preview"}   # optional per-provider model override
LLM_TIMEOUT_S=30
LLM_GEMINI_THINKING=auto   # auto = "low" for Gemini 3 models; none | minimal | low | medium | high
```

A provider with no key is skipped. With no key at all the app still starts, and a call
raises `NotConfiguredError`.

## Usage

```python
from ai_commerce_marketplace.llm import Message, ToolSpec, get_llm_client

llm = get_llm_client()
reply = llm.chat(
    [Message("system", "..."), Message("user", "فين طلبي؟")],
    tools=[ToolSpec("order_get", "One order", {"type": "object", "properties": {...}})],
)
reply.text, reply.tool_calls, reply.provider, reply.failed_providers
```

A tool result goes back as `Message("tool", json_text, tool_call_id=call.id, name=call.name)`,
after the assistant message that carried `tool_calls`.

## OpenAI as a fallback

Put `openai` after the free primary (`LLM_PROVIDERS=gemini,openai,groq`) and set `OPENAI_API_KEY`.
Without the key the entry is skipped, so the same line works for everyone on the team.

- **Default model: `gpt-6-luna`**, the cheapest current OpenAI text model (2026-12: $0.10 input and
  $0.50 output per million tokens). Every cheaper-looking model is being retired:
  `gpt-5-mini` and `gpt-5-nano` on 2026-12-11, `gpt-4o-mini` and `gpt-4.1-mini` on 2027-01-14,
  and `gpt-4.1-nano` is already gone. A retired model answers 404, which skips to the next provider
  rather than stopping the chain, but you lose the fallback. Pin another model with
  `LLM_MODELS={"openai": "gpt-6.1-terra"}` or `LLM_PROVIDERS=gemini,openai=gpt-6.1-terra,groq`
  ($1 / $5, a step up if the small model picks the wrong tool).
- **Request shape.** OpenAI wants `max_completion_tokens`, and its newer models reject any
  `temperature` but the default. The adapter sends the first and omits the second for `openai`
  only (`ProviderSpec.max_tokens_field` and `send_temperature`); Groq, Grok and OpenRouter keep
  `max_tokens` and `temperature`. A 400 would otherwise be an `InvalidRequestError`, which stops
  the whole chain.
- **Before relying on a model**, run `uv run python -m scripts.llm_probe`. It sends one real
  tool-calling request per entry and prints `OK`, `WEAK` or `NOTOOL`. The model pages do not
  always say whether a model calls tools, and a model that reasons first can spend its whole
  `max_tokens` on hidden thinking and answer with nothing (the reranker uses `max_tokens=600`).

## Fallback

`FallbackClient` tries providers in order. It moves on after a rate limit, an outage, a timeout,
a bad key or an unusable answer. It stops at once on `InvalidRequestError` (our own request is
wrong, so another provider would only hide the bug). `reply.failed_providers` says who failed.

## Lessons from the first live run

- **Gemini 3 thinks at `high` by default.** That made one short answer take 26 seconds, and the
  thinking tokens count against `max_tokens`, so the reply was cut after a few words
  (`finish=length`). The client now sends `thinkingLevel: low` for `gemini-3*` models
  (`LLM_GEMINI_THINKING` to change it).
- **A provider that does not know the model (HTTP 404) no longer stops the chain.** Groq retired
  `llama-3.3-70b-versatile` on 2026-08-16; the default is now `openai/gpt-oss-120b`. Model names
  change often: set `LLM_MODELS` when a provider answers `model_not_found`.
- The log line for a failed provider now says why, not just the code.

## Notes

- Keys travel in headers only, never in URLs, and are not part of `repr()`.
- Gemini 3 needs a "thought signature" returned with each function call. It is kept in
  `ToolCall.provider_data` and sent back automatically. Calls made by another provider get a
  placeholder, which is documented by Google but is not covered by a live test.
- The client is synchronous, like the services and tools. Wrap it with `run_in_threadpool`
  in async routes.
- Tests use `httpx.MockTransport`: no network, no keys.
