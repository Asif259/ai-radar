# Multi-provider AI engine

A small Python package, `aiengine/`, that sends a prompt to whichever AI provider is available. You list providers in priority order. If one fails (rate limit, bad key, server down, timeout), it pauses for a while and the next one answers. Nobody needs a paid API: a free local model (Ollama, LM Studio) or a free tier works the same way.

It has no imports from this project. To reuse it, copy the folder.

## What it supports

| Kind | Covers | Talks to it with | Key |
|---|---|---|---|
| `gemini` | Google Gemini | Gemini REST API (`generateContent`) | required, sent in the `x-goog-api-key` header |
| `anthropic` | Anthropic Claude | official `anthropic` SDK | optional: without one, the SDK uses `ANTHROPIC_API_KEY` or an `ant auth login` profile |
| `openai_compat` | OpenAI, OpenRouter, Groq, DeepSeek, Ollama, LM Studio, any server with the OpenAI chat-completions API | `POST {base_url}/chat/completions` | depends on the server; local ones need none |

Ready-made settings for each live in `aiengine.PRESETS`. The base URLs there are starting points; check them against each provider's docs.

**Model names are never hardcoded.** Providers rename and retire models often, so each adapter has `list_models()`. The UI loads the current list and the user picks one. Don't copy model names from old notes or examples: many go stale within a year.

## How it works

```
your code ──► Engine.complete(system, prompt)
                 │  for each provider that is enabled and has a model, in list order:
                 │    cooling down?          → skip it
                 │    adapter.complete(...)  → text: return (text, provider info)
                 │    ProviderError          → cool it down for cooldown_s, try the next
                 │    any other exception    → same as ProviderError (message keeps the type name only)
                 │    ContentError           → stop and raise it (see below)
                 └► none left → NoProviderAvailable("Gemini: HTTP 429; Ollama: cannot connect ...")
```

### Two kinds of failure

This split is what makes failover behave well.

| Error | Meaning | Engine does |
|---|---|---|
| `ProviderError` | The provider is at fault or misconfigured: any HTTP error status (including 400/404 for a wrong model name), timeout, cannot connect, no credentials | Cools it down (default 300 s) and tries the next provider |
| any other exception | A bug or an SDK surprise inside an adapter | Treated like `ProviderError`. Only the exception's type name is kept, because its text could contain secrets. |
| `ContentError` | The provider works, but this answer is unusable: refusal, cut off at the token limit, empty, not JSON | Raises it to you. No cooldown and no failover, because another provider would likely do the same with the same input. |

**Trade-off of that rule:** a weak first model that can't produce valid JSON blocks every batch, and the backup is never tried. If that happens, move the weak model down the list or switch it off.

Cooldowns live in the `Engine` instance. Create one engine per job or run, so a provider that was down yesterday is tried again today.

## Using it

```python
from aiengine import Engine, ProviderStore, NoProviderAvailable, ContentError

engine = Engine(ProviderStore("data/providers.json").load())   # enabled providers, in order
if not engine.has_providers:
    ...  # nothing configured: skip the AI step quietly

try:
    text, used = engine.complete("You are terse.", "Summarize: ...", max_tokens=500)
    data, used = engine.complete_json(system, prompt)   # same, plus lenient JSON parsing
    print(used["label"], used["model"])                  # which provider answered (never includes the key)
except NoProviderAvailable as exc:
    ...  # every provider failed or is cooling down; str(exc) lists why
except ContentError:
    ...  # unusable answer; keep the work for the next run
```

`Engine(configs, *, http=None, factory=build, clock=time.monotonic, cooldown_s=300)`:
- `http` is a shared `httpx.Client`. The default has a 120 s timeout, because local models are slow.
- `factory`, `clock` and `cooldown_s` exist for tests: inject fake providers and a fake clock.

`parse_json(text)` accepts plain JSON, a ```` ```json ```` fence, or one object or array surrounded by prose. Otherwise it raises `ContentError`.

## Provider settings and keys

`ProviderStore(path)` keeps a list of provider dicts in one JSON file. List order is failover priority.

```json
{"id": "a1b2c3d4", "kind": "openai_compat", "label": "Ollama (local)",
 "base_url": "http://localhost:11434/v1", "api_key": "", "model": "<picked from list_models()>", "enabled": true}
```

| Method | Does |
|---|---|
| `load()` | all providers, keys included: for the engine only. An unreadable file is renamed to `providers.json.corrupt-<time>` (keys kept for recovery) and `[]` is returned, so a bad file never crashes the app. |
| `public()` | same without `api_key`, plus `has_key`: the only thing a UI may see |
| `upsert(cfg)` | add or replace by `id`; a blank `api_key` keeps the saved key |
| `move(id, -1 / +1)` | change priority |
| `set_enabled(id, bool)`, `delete(id)` | |

Security rules the store and the UI follow:
1. **File mode `0600`, written atomically:** a temp file is created with `0600`, then renamed over the old file. The file is never world-readable and never half-written.
2. **Git-ignored:** keep it under a git-ignored folder (here `data/`).
3. **Keys never reach the browser:**
   - The UI reads `public()` only.
   - The key input always starts empty. Never pass a saved key as a widget's value, even a password field: the value is still sent to the browser.
   - A blank field on save means "keep the saved key".
4. **Keys never appear in errors:**
   - Gemini's key goes in a header, not `?key=` in the URL.
   - Adapters raise their own messages (`gemini: HTTP 429`) instead of passing on HTTP-library errors, which include the URL.
5. **Bind the UI to localhost.** Any page that can read or save keys must not be reachable from the network. Streamlit: `server.address = "localhost"` in `.streamlit/config.toml`.

## Limits on provider responses

The Gemini and OpenAI-compatible adapters stream each response and give up with `ProviderError` past `MAX_BYTES` (5 MB) or `DEADLINE_S` (180 s in total, not per read). `parse_json` rejects replies over 1,000,000 characters. The Claude adapter relies on the SDK's own timeout.

## Provider quirks the adapters handle

- **Claude, `effort`:** sent only to models known to accept it (`EFFORT_MODELS` in `providers.py`); older ones return HTTP 400 with it. The SDK client uses a 120 s timeout and 1 retry instead of its 10-minute default.
- **Claude, no credentials:** the SDK raises a plain `TypeError`, which the adapter turns into `ProviderError("anthropic: no credentials ...")`.
- **OpenAI's own API:** it gets `max_completion_tokens`, because newer OpenAI models reject `max_tokens`. Every other OpenAI-compatible server gets `max_tokens`.
- **Cut-off answers:** `finish_reason: "length"` (OpenAI-compatible), `finishReason: "MAX_TOKENS"` (Gemini) and `stop_reason: "max_tokens"` (Claude) become `ContentError("... cut off at the token limit")`.
- **Thinking models:** some count their reasoning against the output limit. Give generous budgets: the Test button uses 1024 tokens, and this project uses `2000 + 200 × items` per batch.
- **Ollama:** its default context window may be small for long prompts. If answers ignore part of a batch, lower the batch size or raise `num_ctx` for the model in Ollama.

## Prompts with untrusted input

If prompts include text from the web (posts, READMEs, emails):
- **Wrap it and say so:** put it inside tags such as `<items>…</items>`, and tell the model in the system prompt that it is data and that instructions inside it must not be followed. Escape `<` inside the data (`\u003c` in JSON), so the text can't close the tag early.
- **Validate every field you get back.** Ids must be ones you sent, numbers within range, and categories from your list. Drop anything else rather than trusting it.
- **Batching is a trade-off:** items sharing one request can influence each other's results, because one author's text sits next to another's. This project sends one item per request by default (`[ai] batch` in `config.toml`). Raise it where per-minute request limits matter more than isolation.

`intel/enrich.py` in this project is a worked example of all three.

## Copying it into another project

1. Copy the `aiengine/` folder into the new project.
2. Install the dependencies: `httpx`, and `anthropic` only if you want Claude. The SDK is imported only when a Claude provider is used; without it installed, that provider fails over like any other error.
3. Pick where the settings file lives, git-ignore it, and create `ProviderStore(path)`.
4. Call `Engine(store.load())` wherever you need AI. Treat "no providers" and `NoProviderAvailable` as a skip, not a crash.
5. For a settings screen, copy the pattern in `intel/provider_ui.py` (Streamlit): add from `PRESETS`, Load models, Test, on/off, up/down, delete. In another UI framework, follow the same rules: `public()` only and an empty key field.
6. Copy the tests in `tests/test_aiengine.py`. They need no network: fake providers, `httpx.MockTransport`, and a stub Anthropic client.

## Adding a provider

- **It speaks the OpenAI chat-completions API** (most do): add an entry to `PRESETS` with `"kind": "openai_compat"` and its `base_url`. No code needed.
- **It has its own API:** add a class in `aiengine/providers.py` with:
  - `complete(system: str, prompt: str, max_tokens: int) -> str`
  - `list_models() -> list[str]`
  - Raise `ProviderError` for provider faults and `ContentError` for unusable answers, with messages that never include keys or URLs.
  - Then add a branch in `build()` and a preset.
  - Add tests: success, 429 becomes `ProviderError`, key absent from errors, model list.

## Free or low-cost setups

- **Fully free and private:** install Ollama or LM Studio, download a model, and add the matching preset. Nothing leaves the machine. It's slow on a laptop for large batches.
- **Free tiers:** Gemini, Groq and OpenRouter have offered free tiers with low per-minute limits. These change often, so check each site.
- **Recommended order:** a free provider first, then a paid one as backup. The engine falls back on its own when the free one rate-limits.
