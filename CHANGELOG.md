# Changelog

All notable changes to this repository are documented here.

## [Unreleased]

### Added

- Gated paid Meta Model API mode in `live/smoke_free.py`: `--provider meta`
  requires `--allow-paid-meta` and a `--max-cost-usd` cap (default 0.25),
  accepts only published-price Muse Spark models (default `muse-spark-1.3`),
  uses `https://api.meta.ai/v1` via the OpenAI-compatible route with
  `max_tokens=1024`, aborts between scenarios when estimated cost reaches the
  cap, and records `kind: "live-paid-meta-smoke"` / `free_tier: false` with
  estimated cost and no key values. Not executed (no `MODEL_API_KEY` available).

### Documentation

- Added `docs/META_MODEL_API.md` with verified public provider facts for Meta
  Model API (`https://api.meta.ai/v1`, `muse-spark-1.3`, 1,048,576-token
  context, Responses / OpenAI-compatible Chat Completions / Anthropic Messages
  endpoints, Bearer `MODEL_API_KEY`) and recorded that it is pay-as-you-go with
  no stated free tier. No live call was made under the locked free-only rule;
  `muse-clone` remains an OpenAI-compatible loopback mock. A separate opt-in
  paid Meta mode is implemented and gated off by default.

## [1.0.0] — 2026-12-20

### Added

- **40-test offline crewAI workflow suite** (`harness/test_workflows.py`)
  against loopback clones of OpenCode, Gemini, and Meta Muse wire formats,
  covering crews, tools, hierarchical process, structured output, guardrails,
  flows, routing, retries, timeouts, concurrency, and async execution.
- **Minimal dependency bootstrap** (`scripts/bootstrap.sh`,
  `requirements-min.txt`): fetches upstream `crewAIInc/crewAI` at pinned
  commit `bb07bbc` via sparse/filtered clone (no fork) and installs 80 packages
  (~206 MB venv) that work on Alpine/musl/aarch64.
- **Extended offline coverage** (`harness/test_extras.py`): CEL declarative
  `Flow.from_declaration` (`expression`/`each`/`if`), invalid-CEL rejection,
  streaming crew chunks, guardrail exhaustion, HTTP 429 + `Retry-After`
  backoff paths, MCP stdio discovery/tool call, MCP HTTP config resolution, and
  LanceDB unified memory remember/recall/forget plus Flow auto-memory checks
  (LanceDB tests run in x86_64 CI where wheels exist).
- **Mock failure injection** (`harness/mock_backends.py`): deterministic HTTP
  429 responses with optional `Retry-After` header in both OpenAI-compatible
  and Gemini `generateContent` clones.
- **VektorFlow adapter package** (`vektorflow_crewai/`):
  - declarative `WorkflowSpec` → crewAI `Flow`/`Crew` compilation with step
    dependencies, `and_`/listeners, output context chaining, template
    interpolation, and optional CEL `when` conditions;
  - deterministic `ToolRegistry` with Pydantic argument schemas and built-in
    offline e-commerce tools;
  - `LocalRunStore` (atomic JSON files) and optional free-tier
    `SupabaseRunStore` REST contract;
  - optional FastAPI jobs API (`/health`, `/v1/workflows`,
    `/v1/workflows/{workflow}/runs`, `/v1/runs/{run_id}`);
  - explicit `_skip_auto_memory = True` on compiled Flows to avoid implicit
    LanceDB/OpenAI memory in free-only environments;
  - env-placeholder expansion for MCP headers with fail-closed missing-env
    errors.
- **Adapter contract tests** (`harness/test_adapter.py`, 11 tests): spec
  validation, missing tool/LLM errors, CEL branch skip/run, offline e-commerce
  workflow, failed-run persistence, tool schema build, local store round-trip
  and traversal rejection, Supabase REST contract via mocked HTTP transport,
  MCP env expansion, FastAPI jobs lifecycle, and MCP stdio end-to-end run.
- **Offline e-commerce demo** (`examples/ecommerce_spec.py`,
  `examples/ecommerce_demo.py`, evidence in
  `examples/output/ecommerce-demo-offline.json`): order triage → stock check →
  customer reply draft through the adapter and loopback mock.
- **Live free-tier smoke upgrades** (`live/smoke_free.py`): native Gemini and
  OpenRouter `:free` support, OpenRouter non-`:free` rejection, optional
  `--suite extended` (flow, guardrail retry, adapter two-step flow), and
  OpenRouter `usage.cost` preflight verification that aborts on non-zero cost.
- **Packaging metadata** (`pyproject.toml`) with optional free extras
  (`cel`, `mcp`, `api`, `all`) and `scripts/bootstrap_extras.sh`.
- **CI** (`.github/workflows/ci.yml`): 40 offline tests on Python 3.12/3.13,
  x86_64 extras + adapter tests with coverage, and `pip-audit` dependency audit.
- **Hygiene and docs:** MIT `LICENSE`, `SECURITY.md`, `CONTRIBUTING.md`,
  `docs/UPSTREAM_FINDINGS.md`, refreshed `README.md`, `docs/REPORT.md`, and
  GitHub Pages site.

### Verified evidence

- Offline workflow suite: **40/40** pass in both minimal (`/root/cvenv-min`)
  and full-dev (`/root/cvenv`) environments; CI runs on Python 3.12 and 3.13
  after this release are recorded in the workflow run history.
- Adapter tests: **11/11** pass locally in `/root/cvenv` (7 pass + 4 skip in
  minimal `/root/cvenv-min` because CEL/MCP/FastAPI extras are absent).
- Extras tests: **10 pass + 3 skipped** locally (LanceDB skipped on musl);
  LanceDB tests run in x86_64 CI via `scripts/bootstrap_extras.sh`.
- Adapter line coverage: **88%** (565 statements, 66 missed) across adapter +
  extras tests in `/root/cvenv`; CI reports coverage on x86_64.
- Live Gemini free-tier: **5/5** basic and **8/8** extended scenarios, 0
  retries, 1,324 tokens in 10.17 s for the extended run; evidence in
  `live/results/`.
- Live OpenRouter `:free`: **5/5** basic scenarios on `z-ai/glm-5.3:free` with
  preflight `usage.cost = 0` verified; evidence in `live/results/`. Earlier
  `google/gemma-4-31b-it:free` attempts recorded shared-pool HTTP 429 behavior
  (4/5) and are kept as honest quota evidence.
- `pip-audit`: 0 known vulnerabilities in `requirements-min.txt` (73 resolved
  dependencies) and in the installed `/root/cvenv` environment
  (`--skip-editable`).

[1.0.0]: https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/releases/tag/v1.0.0
