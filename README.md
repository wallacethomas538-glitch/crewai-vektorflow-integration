# crewAI × VektorFlow — integration suite, adapter, and free-only dependency sets

[![CI](https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/actions/workflows/ci.yml/badge.svg)](https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Offline integration test harness and thin free-only adapter for evaluating
[crewAI](https://github.com/crewAIInc/crewAI) (pinned commit `bb07bbc`,
v1.15.52, MIT) as an orchestration layer for VektorFlow.

No fork: `scripts/bootstrap.sh` fetches upstream at the pinned commit and
installs only what is needed. Live smoke tests are optional and use free-tier
keys supplied through the environment or `--key-file`; no key is stored in the
repo. No paid APIs, paid keys, paid services, or paid fallbacks are used.

Report: https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/

## Status (2026-12-20, v1.0.0)

- **40 / 40 offline workflow tests pass** with the minimal dependency set
  (80 packages, ~206 MB venv) on Alpine 3.21 aarch64 inside Z2Term; also
  40/40 in the full-dev venv and on GitHub Actions Python 3.12 and 3.13.
- **11 / 11 adapter contract tests pass** in the full-dev venv (7 pass + 4
  skipped in the minimal venv where optional CEL/MCP/FastAPI extras are
  absent) and in x86_64 CI.
- **13 extras tests** cover CEL declarative flows, streaming, guardrail
  exhaustion, HTTP 429/`Retry-After` backoff, MCP stdio/HTTP, and LanceDB
  memory. 10 pass + 3 LanceDB skips locally on musl; **all 13 pass in x86_64
  CI** (24 adapter + extras tests passed there in 14.4 s, adapter line
  coverage 88%).
- **CI passing** on commit `44214aa` (run `50632641078`): 3 jobs —
  offline matrix (Python 3.12/3.13), adapter + extras (x86_64), and
  `pip-audit` dependency audit (0 known vulnerabilities in both pinned
  requirements files).
- **Offline e-commerce adapter demo** runs order triage → stock check →
  customer reply draft through a crewAI Flow against the loopback mock
  (3 steps, 5 mock requests, evidence committed).
- **Live free-tier smoke** (separate from the 40 mock tests, never added to
  that count):
  - Gemini `gemini/gemini-3.5-flash-lite`: **5/5** basic, **8/8 extended**
    (flow, guardrail retry, adapter two-step flow), 0 retries, 1,324 tokens in
    10.17 s for the extended run.
  - OpenRouter `z-ai/glm-5.3:free`: **5/5** basic, **8/8 extended**, 0 retries,
    preflight `usage.cost = 0` verified, 35.0 s for the extended run.
  - Earlier `google/gemma-4-31b-it:free` attempts (4/5 due to shared-pool
    HTTP 429) are retained as honest quota evidence.
- **MIT licensed**; `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, and
  `docs/UPSTREAM_FINDINGS.md` included.

## Quick start

```sh
# 40 offline workflow tests on a minimal free-only venv
./scripts/bootstrap.sh

# x86_64 Linux: add free extras (LanceDB, CEL, MCP, FastAPI), adapter tests,
# extras tests, and coverage
./scripts/bootstrap_extras.sh

# Offline adapter demo (loopback mock, no keys), writes to examples/output/
.venv/bin/python examples/ecommerce_demo.py
```

`bootstrap.sh`:
1. sparse/filtered shallow clone of `crewAIInc/crewAI` at the pinned commit
   (skips upstream's large docs tree; no fork);
2. creates `.venv` and installs `requirements-min.txt` (74 pinned packages);
3. installs `lib/crewai-core`, `lib/cli`, `lib/crewai` editable with
   `--no-deps` (80 packages total, ~206 MB);
4. runs the 40 workflow tests.

Environment overrides: `CREWAI_DIR` (source cache dir), `VENV_DIR` (default
`.venv`), `PYTHON` (default `python3`).

## VektorFlow adapter (`vektorflow_crewai`)

A small, optional-dependency-friendly package that compiles a declarative
`WorkflowSpec` into crewAI `Flow` + single-agent `Crew` steps.

```python
from vektorflow_crewai import LocalRunStore, ToolRegistry, VektorFlowAdapter

spec = {
    "name": "order-triage",
    "tools": [{"name": "lookup_order", "description": "Look up an order"}],
    "agents": [{
        "id": "triage", "role": "Triage", "goal": "Classify orders",
        "backstory": "You check order status.", "llm": "default",
        "tools": ["lookup_order"],
    }],
    "steps": [{
        "id": "triage", "agent": "triage",
        "description": "Triage order ${order_id} with lookup_order.",
        "expected_output": "status and risk",
    }],
}
adapter = VektorFlowAdapter(
    spec,
    registry=my_registry,          # ToolRegistry with lookup_order registered
    llms={"default": my_llm},      # free/local or free-tier LLM only
    store=LocalRunStore("./runs"),
)
record = adapter.run({"order_id": "VF-1001"})
```

Features:
- dependency DAG validation (duplicate/unknown references and cycles rejected),
  `@start` / `@listen` / `and_` compilation, output context chaining,
  `${var}` templates, optional CEL `when` conditions (free `cel-python`);
- `ToolRegistry` exposing Python callables with Pydantic schemas, plus built-in
  deterministic `lookup_order` / `lookup_inventory` demo tools;
- MCP server configs (stdio/http/sse) with `${ENV_VAR}` expansion and
  fail-closed missing-env errors (free `mcp` extra);
- `LocalRunStore` (atomic per-run JSON) and optional free-tier
  `SupabaseRunStore` REST adapter (HTTP contract tested via mocked transport);
- optional FastAPI jobs API (`/health`, `/v1/workflows`,
  `/v1/workflows/{workflow}/runs`, `/v1/runs/{run_id}`) with free
  `fastapi`/`uvicorn`;
- explicitly sets `_skip_auto_memory = True` on compiled Flows so free-only
  installs never trigger crewAI's implicit LanceDB/OpenAI memory. Explicit
  free memory can still be attached.

Installable via `pyproject.toml` (`vektorflow-crewai==1.0.0`) with optional
extras `cel`, `mcp`, `api`, `all`; `scripts/bootstrap_extras.sh` installs it
editable with `--no-deps` after the pinned dependency set.

Demo spec and recorded output: `examples/ecommerce_spec.py`,
`examples/ecommerce_demo.py`, `examples/output/ecommerce-demo-offline.json`.

## Layout

```
vektorflow_crewai/             adapter package (spec, registry, adapter, stores, api)
harness/mock_backends.py       loopback mock of 3 provider wire formats + 429/500/delay injection
harness/conftest.py            pytest fixtures + telemetry opt-out
harness/test_workflows.py      40 offline workflow tests
harness/test_adapter.py        11 adapter contract tests
harness/test_extras.py         13 extras tests (CEL, streaming, retries, MCP, LanceDB)
requirements-min.txt           74 pinned third-party packages
requirements-extras.txt        pinned free extras for x86_64
scripts/bootstrap.sh           fetch upstream + minimal venv + 40 tests
scripts/bootstrap_extras.sh    add extras + adapter + coverage
scripts/build_pages.py         render docs/REPORT.md -> docs/index.html
live/smoke_free.py             live free-tier smoke (basic 5 / extended 8)
live/results/                  recorded live-run JSON evidence (no keys)
examples/                      e-commerce spec, demo runner, recorded output
.github/workflows/ci.yml       CI: offline matrix, adapter+extras, pip-audit
docs/REPORT.md                 full report: results, findings, caveats
docs/UPSTREAM_FINDINGS.md      upstream findings and suggested directions
docs/META_MODEL_API.md         verified Meta Model API/provider facts; paid pay-as-you-go, not used
docs/index.html                generated GitHub Pages report
SECURITY.md · CONTRIBUTING.md · CHANGELOG.md · LICENSE
```

## Live free-tier smoke (separate from the 40 offline tests)

The 40 offline tests remain deterministic mock verification. Live smoke runs
are optional and recorded separately as **live-verified**; never add their
counts to the mock 40/40.

```sh
# Gemini native provider (free-tier AI Studio key)
GEMINI_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider gemini --model gemini/gemini-3.5-flash-lite --suite extended

# OpenRouter :free model (non-:free ids are rejected)
OPENROUTER_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider openrouter --model z-ai/glm-5.3:free --suite extended

# Meta Model API (PAID, opt-in; disabled without --allow-paid-meta)
# muse-spark-1.3 is pay-as-you-go, no free tier; use only with explicit approval
MODEL_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider meta --model muse-spark-1.3 \
  --allow-paid-meta --max-cost-usd 0.25 --suite extended
```

- `--suite basic` runs 5 scenarios: raw LLM call, single-agent task, tool
  call, structured output, two-agent crew.
- `--suite extended` adds flow start/listen, guardrail retry-then-pass, and a
  two-step VektorFlow adapter Flow.
- Keys can be passed with `--key-file PATH`; key values are never written to
  results JSON. The script retries transient 429/timeout errors with backoff
  and records attempts/latency/token usage.
- OpenRouter runs perform a preflight tiny request with `usage.include=true`
  and read `usage.cost`; a non-zero reported cost aborts before further
  requests. Gemini responses do not report billing/cost, so zero cost cannot
  be independently verified from the response — the key is a user-supplied
  free-tier key and no paid fallback is configured.
- Meta runs are **paid** and gated by `--allow-paid-meta` plus a cost cap
  (`--max-cost-usd`, default 0.25 checked between scenarios). Unknown-cost
  model ids are rejected; results are labelled `live-paid-meta-smoke` and
  `free_tier: false`, with cost estimated from published rates. This mode has
  not been executed (no `MODEL_API_KEY` was available). See
  `docs/META_MODEL_API.md`.

Recorded evidence:
- `live/results/live-smoke-gemini-20261220T121511Z.json` — basic 5/5, 7 calls, 940 tokens, 5.02 s
- `live/results/live-smoke-gemini-20261220T132933Z.json` — extended 8/8, 12 calls, 1,324 tokens, 10.17 s
- `live/results/live-smoke-openrouter-20261220T133527Z.json` — basic 5/5 on `z-ai/glm-5.3:free`, cost 0 preflight verified
- `live/results/live-smoke-openrouter-20261220T134012Z.json` — extended 8/8 on `z-ai/glm-5.3:free`, 35.0 s, cost 0 preflight verified
- `live/results/live-smoke-openrouter-20261220T132301Z.json` and `...T133359Z.json` — `google/gemma-4-31b-it:free` 4/5 attempts limited by shared-pool 429; kept as quota evidence

## What is tested

- **Core crews** (OpenCode clone): sequential multi-agent, task context
  chaining, expected_output propagation, async kickoff, callbacks, `max_iter`,
  prompt composition, token usage.
- **Tools + hierarchical** (Gemini clone): prompt-based ReAct tool invocation,
  schema-derived args, multi-tool selection, tool exception handling,
  hierarchical process.
- **Structured output + guardrails** (Muse clone): `output_pydantic` (flat and
  nested), `output_json`, guardrail pass, retry-then-pass, exhaustion.
- **Flows**: `@start`/`@listen`/`@router`, `or_`/`and_`, dict and Pydantic
  state, async kickoff, crew inside flow, multiple starts; CEL declarative
  `Flow.from_declaration` with `expression`/`each`/`if` (extras).
- **Integration and robustness**: custom OpenAI-compatible and native Gemini
  routing, 500 retry, 429 + `Retry-After` retry/backoff, timeout, sampling
  params, concurrent crews, async tasks, streaming chunks, MCP stdio/HTTP,
  LanceDB memory (x86_64 CI), end-to-end flow across all three clones.

## Minimal dependency set — what was cut

Kept in `requirements-min.txt`: pydantic stack, openai, google-genai,
instructor, httpx, aiofiles, aiosqlite, cryptography, portalocker, appdirs,
numpy, PyJWT, PyYAML, python-dotenv, json5/jsonref/json-repair, opentelemetry
(imported at import time), pytest.

Free extras added by `requirements-extras.txt`/`scripts/bootstrap_extras.sh`
(where wheels exist, i.e. x86_64 Linux): `lancedb==0.42.1`,
`cel-python==0.5.0`, `mcp==1.30.0`, `fastapi==0.168.3`, `uvicorn==0.58.0`,
`coverage==7.13.5`.

Not covered even with extras: qdrant memory backend, PDF/knowledge sources,
spreadsheet tools, CLI/TUI (`textual`/`typer`).

Workaround used in tests and adapter: Flows set the private class flag
`_skip_auto_memory = True` because Flow otherwise constructs a LanceDB-backed
`Memory` unconditionally. CI proves default Flow auto-memory works when
`lancedb` is installed.

## Caveats (read before relying on this)

- The three provider clones are **deterministic API-shape mocks**, not live
  providers. They prove crewAI routing, parsing, tool loops, flows, retries,
  and structured-output handling — not model quality.
- **Meta Model API / Muse** (`muse-spark-1.3`) official docs were checked on
  2026-12-20: base URL `https://api.meta.ai/v1` with Responses, OpenAI-compatible
  Chat Completions, and Anthropic Messages endpoints. It is **pay-as-you-go**
  (e.g. $1.25/1M input, $4.25/1M output for Muse Spark 1.3, no stated free
  tier), so under the free-only default no live call was made and no paid
  fallback exists. An opt-in paid Meta mode is gated off by default; see
  `docs/META_MODEL_API.md`. `muse-clone` remains a deterministic
  OpenAI-compatible loopback clone.
- Gemini tool use in crewAI 1.15.52 is prompt-based ReAct, not native
  function calling.
- `step_callback` does not fire for a single-shot final answer (only after a
  tool/iteration step).
- `SupabaseRunStore` is verified against a mocked HTTP transport, not a live
  Supabase project.
- Live smoke covers two free models (Gemini 3.5 Flash-Lite and OpenRouter
  `:free` GLM 5.3) with free-tier quota; it does not prove model quality across
  backends, and Gemini cost is not exposed by its API response.
- LanceDB/Flow memory cannot be exercised on the musl/aarch64 host; it is
  verified in x86_64 CI.
- `pip-audit` found 0 known vulnerabilities at the recorded date; re-run before
  deployments. Dependencies are version-pinned but not hash-locked across
  platforms.

## License

MIT — see `LICENSE`.

Full details: `docs/REPORT.md` or
https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/
