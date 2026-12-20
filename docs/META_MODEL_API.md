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
- No paid path or live Meta provider integration was added to the code,
  scripts, or CI.
- The existing offline `muse-clone` in `harness/mock_backends.py` remains a
  deterministic **OpenAI-compatible loopback wire-format clone**. It exercises
  crewAI's OpenAI-compatible routing/parsing and is not evidence of live Meta
  Model API compatibility.
- The provider facts above are from public docs only; live request/response
  behavior (headers, usage fields, tool-call format, error shapes, billing)
  is unverified against the real endpoint.

## What would be needed for live verification

Only after Wallace explicitly lifts the free-only rule for Meta Model API and
confirms funds/credits are available:

1. Provide `MODEL_API_KEY` through the environment or a local key file (never
   commit it; never write it to result JSON).
2. Add a separate, opt-in `meta` provider mode to `live/smoke_free.py` (or a
   clearly named paid-provider script) pointed at
   `https://api.meta.ai/v1` with `--model muse-spark-1.3`, using the
   OpenAI-compatible Chat Completions endpoint first and optionally checking
   Responses API usage fields.
3. Decide whether to add a small cost preflight / token cap and record usage
   evidence separately from the 40-test offline suite.
4. Optionally extend the offline mock with Anthropic Messages-format and
   Responses API clones if those protocols need deterministic coverage.

Until then, the 40-test offline count, 11 adapter tests, 13 extras tests, and
free-tier Gemini/OpenRouter live evidence remain the verified scope.
