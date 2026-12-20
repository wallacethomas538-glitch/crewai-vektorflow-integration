# Meta Model API (Muse) — verified provider facts and free-only status

Recorded: 2026-12-20 from public docs at `https://dev.meta.ai/docs/quickstart`,
`/docs/overview`, `/docs/authentication`, and `/docs/pricing-rate-limits`.
No Meta Model API request was made (see free-only status below).

## Official endpoint facts (from docs)

| Item | Value |
|---|---|
| Base URL | `https://api.meta.ai/v1` |
| Model | `muse-spark-1.3` (also `muse-spark-1.2`, `muse-spark-1.1`) |
| Context window | 1,048,576 tokens |
| Auth | `Authorization: Bearer $MODEL_API_KEY` (keys start `LLM_...`) |
| Responses API | `POST https://api.meta.ai/v1/responses` |
| Chat Completions | `POST https://api.meta.ai/v1/chat/completions` (OpenAI-compatible) |
| Messages API | `POST https://api.meta.ai/v1/messages` (Anthropic Messages format; base `https://api.meta.ai`) |
| SDK compatibility | OpenAI SDK, Anthropic SDK, OpenAI-compatible clients; pass base URL and key explicitly |
| Tool calling | Supported; parallel/streamed tool calls and reasoning replay via Responses API |

### Pricing (pay-as-you-go, Standard mode)

`muse-spark-1.3` (per 1M tokens): cached input **$0.15**, input **$1.25**,
output **$4.25**. There is no free tier stated on the pricing or quickstart
pages; the docs describe Model API as pay-as-you-go. Contributor-mode variants
(`muse-spark-1.3-contributor`, `muse-spark-1.2-contributor`) were removed from
Model API on 2026-12-16 and now fail. Muse Code subscriptions are separate
paid plans.

## Free-only status (IMPORTANT)

VektorFlow/crewAI integration work is under the locked **free-only** rule:
no paid APIs, paid keys, paid services, paid fallbacks. Meta Model API is
documented as pay-as-you-go with per-token charges and no stated free tier.
Therefore:

- No Meta Model API live call, smoke run, or key was used.
- Free-only remains the default: `live/smoke_free.py` has no paid fallback,
  and the explicit Meta mode is gated off unless `--allow-paid-meta` is
  passed (see below). No paid path is enabled in the 40 offline tests,
  adapter, extras, or CI.
- The existing offline `muse-clone` in `harness/mock_backends.py` remains a
  deterministic **OpenAI-compatible loopback wire-format clone**. It exercises
  crewAI's OpenAI-compatible routing/parsing and is not evidence of live Meta
  Model API compatibility.
- The provider facts above are from public docs only; live request/response
  behavior (headers, usage fields, tool-call format, error shapes, billing)
  is unverified against the real endpoint.

## Opt-in paid live mode (implemented, not run)

As of commit after `4a6cd8d`, `live/smoke_free.py` includes a gated
`--provider meta` mode for when Wallace explicitly authorizes Meta Model API
spend:

```sh
MODEL_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider meta --model muse-spark-1.3 \
  --allow-paid-meta --max-cost-usd 0.25 --suite extended
```

Safety properties:

- Blocked unless **both** `--provider meta` and `--allow-paid-meta` are passed;
  without the flag it exits 2 before importing crewAI or making any request.
- Rejects any model id not in the published Standard pricing table
  (`muse-spark-1.3`, `muse-spark-1.2`, `muse-spark-1.1`).
- Uses the OpenAI-compatible Chat Completions route via
  `custom_openai=True`, `base_url=https://api.meta.ai/v1`, and bounds output
  with `max_tokens=1024`.
- Checks estimated cumulative cost against `--max-cost-usd` (default 0.25)
  between scenarios and aborts with exit code 4 if reached.
- Records `kind: "live-paid-meta-smoke"`, `free_tier: false`,
  `paid_provider_authorized: true`, pricing table, estimated cost from
  published token rates and reported usage, and no key values.
- Cost is an **estimate**, not a provider billing invoice; a single in-flight
  scenario can go slightly past the cap before the check. Live behavior of the
  real endpoint (headers, usage fields, tool-call format, billing) remains
  **unverified** until a key is supplied and the run is executed.
- No paid fallback exists for any other provider; Gemini and OpenRouter free
  paths remain free-only.

No `MODEL_API_KEY` was present in the environment or common key-file locations
on 2026-12-20, so this mode has not been executed live.
