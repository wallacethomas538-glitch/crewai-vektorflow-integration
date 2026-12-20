# crewAI → VektorFlow Integration Report

Date: 2026-12-17 · Updated: 2026-12-20 · Release: **v1.0.0**
Upstream repository: https://github.com/crewAIInc/crewAI.git
Upstream commit: `bb07bbc1418718aea632550b16b7ec3194f1f46e`
("fix(cli): reject non-finite values in flow JSON output (#10526)")
Upstream version: crewai 1.15.52 · License: MIT
No fork is maintained: upstream is fetched at the pinned commit by
`scripts/bootstrap.sh`.

## 1. Result summary

| Metric | Result |
|---|---|
| Offline workflow test functions | 40 |
| Offline passed — minimal venv (Alpine/musl/aarch64, Z2Term) | **40 / 40** in 14.6 s (latest run) |
| Offline passed — full-dev venv (same host) | **40 / 40** in 17.6 s (latest run) |
| Offline failed | 0 |
| Offline paid API keys used | 0 |
| External network calls during offline tests | 0 (loopback mock server only) |
| Minimal venv | 80 packages, 205.8 MB installed |
| Adapter contract tests (`harness/test_adapter.py`) | **11 / 11** pass in full-dev venv; 7 pass + 4 skipped in minimal venv (CEL/MCP/FastAPI absent) |
| Extras tests (`harness/test_extras.py`) | **13 tests**: 10 pass + 3 LanceDB skips locally on musl; **13/13 pass in x86_64 CI** |
| Combined adapter + extras in CI | **24 passed** in 14.4 s (all LanceDB tests included) |
| Adapter package line coverage | **88%** (565 statements, 66 missed; same locally and in CI) |
| Offline e-commerce adapter demo | succeeded, 3 steps, 5 mock requests, 4.05 s (`examples/output/ecommerce-demo-offline.json`) |
| Live Gemini — basic suite (separate count) | **5 / 5**, 7 requests, 940 tokens, 5.02 s, 0 retries |
| Live Gemini — extended suite (separate count) | **8 / 8**, 12 requests, 1,324 tokens, 10.17 s, 0 retries |
| Live OpenRouter `:free` — basic suite (separate count) | **5 / 5** on `z-ai/glm-5.3:free`, 7 requests, 1,382 tokens, 20.16 s, `usage.cost = 0` preflight verified |
| Live OpenRouter `:free` — extended suite (separate count) | **8 / 8** on `z-ai/glm-5.3:free`, 12 requests, 2,018 tokens, 35.0 s, 0 retries, `usage.cost = 0` verified |
| Dependency audit (`pip-audit` / OSV) | **0 known vulnerabilities** in `requirements-min.txt` (73 deps), `requirements-extras.txt`, and installed full-dev env |
| License | MIT (`LICENSE`) |
| CI | GitHub Actions: **all 4 jobs passing** on commit `44214aa` (run `50632641078`) |
| Report page | GitHub Pages live: https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/ |

> **Count separation:** the 40 offline workflow tests are deterministic mock
> verification. Adapter tests (11), extras tests (13), and live free-tier smoke
> scenarios are separate suites and are **not** added to the 40/40 offline
> count. Live results are labelled `live-verified` in their JSON evidence.

Environment where the suites were built and run locally: Z2Term on Android 13
kernel (`5.15.197-android13-... (z2term)`), aarch64, Alpine Linux 3.21.10
rootfs (musl libc) — an ordinary Linux userspace inside Z2Term's root
container. CI runs on GitHub-hosted Ubuntu x86_64 runners.

## 2. Layout

```
vektorflow_crewai/             free-only VektorFlow adapter package
  spec.py                      declarative WorkflowSpec / AgentSpec / StepSpec
  registry.py                  deterministic ToolRegistry + e-commerce tools
  adapter.py                   WorkflowSpec -> crewAI Flow/Crew execution
  stores.py                    LocalRunStore + optional Supabase REST store
  api.py                       optional FastAPI jobs API (free OSS)
  errors.py                    AdapterError / SpecError
harness/
  mock_backends.py             loopback clones of 3 provider wire formats + 429 injection
  conftest.py                  pytest fixtures + telemetry opt-out
  test_workflows.py            the 40 offline workflow tests
  test_adapter.py              11 adapter contract tests
  test_extras.py               13 extras tests (CEL, streaming, retries, MCP, LanceDB)
examples/
  ecommerce_spec.py            order triage -> stock check -> reply draft spec
  ecommerce_demo.py            offline demo runner (loopback mock, no keys)
  output/ecommerce-demo-offline.json  recorded demo evidence
live/
  smoke_free.py                live free-tier smoke (basic 5 / extended 8)
  results/                     recorded live-run JSON evidence (no keys)
scripts/
  bootstrap.sh                 fetch upstream + minimal venv + 40 tests
  bootstrap_extras.sh          add free extras, adapter install, extras tests + coverage
  build_pages.py               render docs/REPORT.md -> docs/index.html
requirements-min.txt           74 pinned third-party minimal packages
requirements-extras.txt        pinned free extras (LanceDB, CEL, MCP, FastAPI, coverage)
pyproject.toml                 vektorflow-crewai package metadata + optional extras
.github/workflows/ci.yml       CI: offline matrix, extras/adapter, pip-audit
docs/REPORT.md                 this report (source)
docs/index.html                generated GitHub Pages version
docs/UPSTREAM_FINDINGS.md      upstream findings ready for upstream discussion
docs/META_MODEL_API.md         verified Meta Model API docs + paid/free-only status
SECURITY.md · CONTRIBUTING.md · CHANGELOG.md · LICENSE
```

Run the 40-test offline suite:

```sh
./scripts/bootstrap.sh
```

Run adapter + extras suites (x86_64 Linux where LanceDB wheels exist):

```sh
./scripts/bootstrap_extras.sh
```

Run the offline adapter demo:

```sh
.venv/bin/python examples/ecommerce_demo.py
```

Run the separate live smoke (free-tier key from env or `--key-file`; never
commit keys):

```sh
GEMINI_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider gemini --model gemini/gemini-3.5-flash-lite --suite extended

OPENROUTER_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider openrouter --model z-ai/glm-5.3:free --suite extended
```

Bootstrap details: upstream is fetched with a partial, sparse clone
(`--filter=blob:none`, sparse path `lib`), so it does not download the ~680 MB
`docs/` tree of the upstream repo. Only the three workspace packages are
installed from it with `--no-deps` (`crewai-core`, `cli`, `crewai`); the local
adapter is installed editable with `--no-deps` in the extras script.

## 3. How the three provider clones work (and what they are NOT)

All three are **local deterministic clones of API wire formats**, not real
provider endpoints:

| Backend | Wire format cloned | How crewAI reaches it |
|---|---|---|
| OpenCode clone (`opencode-clone`) | OpenAI-compatible `POST /v1/chat/completions` | `LLM(model=..., custom_openai=True, base_url=...)` → native OpenAI provider |
| Gemini clone (`gemini-clone`) | Google `POST /v1beta/models/<m>:generateContent` | `LLM(model=..., provider="gemini", client_params={"http_options": {"base_url": ...}})` → native google-genai SDK |
| Meta Muse clone (`muse-clone`) | OpenAI-compatible `POST /v1/chat/completions` | same native OpenAI-compatible route with a distinct model id |

The mock server also supports deterministic failure injection used by the
robustness tests: HTTP 500 (`fail_next`), per-request delay (`delay_seconds`),
and HTTP 429 rate limits with optional `Retry-After` header (`rate_limit_next`,
`retry_after`), for both OpenAI-compatible and Gemini endpoints. Streaming SSE
is emitted when the request sets `stream: true`.

Caveats:

- **Meta Model API / Muse (real provider):** public docs were verified on
  2026-12-20 (base URL `https://api.meta.ai/v1`, model `muse-spark-1.3`,
  1,048,576-token context, Responses / OpenAI-compatible Chat Completions /
  Anthropic Messages endpoints, Bearer `MODEL_API_KEY`). The provider is
  **pay-as-you-go** with no stated free tier (Standard Muse Spark 1.3:
  $1.25/1M input, $4.25/1M output, $0.15/1M cached input). Under the locked
  free-only rule **no live call or key was used**; an opt-in paid Meta mode is
  implemented in `live/smoke_free.py` and gated off by default (see
  `docs/META_MODEL_API.md`). `muse-clone` remains a deterministic
  OpenAI-compatible loopback wire-format clone and is **not** evidence of
  live Meta Model API compatibility.
- Responses are deterministic (schema-generated JSON for structured-output
  tests, ReAct lines for Gemini prompt tools, tool calls for native paths).
  This exercises crewAI's real routing, parsing, retries, flows and agent
  loops, but does **not** measure live-model quality.
- Telemetry is disabled by the harness via `OTEL_SDK_DISABLED`,
  `CREWAI_DISABLE_TELEMETRY`, `CREWAI_DISABLE_TRACKING`, `CREWAI_TESTING`,
  `CREWAI_DISABLE_VERSION_CHECK`.

## 4. Dependency sets: minimal vs free extras

### Minimal set (Android / Z2Term / Alpine aarch64)

`requirements-min.txt` (74 pinned packages) + 3 editable crewAI packages =
80 packages, **205.8 MB**. 40/40 offline tests pass. The earlier full install
attempt was 306.8 MB and still could not install the heavy extras on musl.

Packages needed at import time that are easy to miss:
`cryptography` (token manager), `portalocker`, `appdirs`, `numpy` (RAG core),
`opentelemetry-api`, `opentelemetry-sdk`,
`opentelemetry-exporter-otlp-proto-http` (telemetry is imported by
`crewai_core.auth.oauth2` even when disabled).

Deliberately excluded from the minimal set (and why):

| Package(s) | Feature lost | Now verified where |
|---|---|---|
| `lancedb` | Unified memory storage; also blocks Flow auto-memory on init unless `_skip_auto_memory = True` or explicit memory supplied | x86_64 CI extras job (tests 51–53 pass) |
| `cel-python` (+ `google-re2`) | CEL expression conditions in Flows and adapter `when` | local full-dev venv + x86_64 CI (tests 41–42, adapter 03) |
| `mcp` | MCP tool integration | local full-dev venv + x86_64 CI (tests 49–50, adapter 09/11) |
| `fastapi`, `uvicorn` | Optional adapter jobs API | local full-dev venv + x86_64 CI (adapter 10) |
| `qdrant-client` | Alternative memory backend | not exercised |
| `pdfplumber`, `pdfminer.six`, `pillow`, `pypdfium2` | PDF knowledge sources | not exercised |
| `openpyxl` | Spreadsheet tools | not exercised |
| `textual`, `typer`, `sse-starlette`, … | CLI/TUI/HTTP-server extras | not exercised |

### Free extras (`requirements-extras.txt`)

Pinned direct extras, all free/open-source: `lancedb==0.42.1`,
`cel-python==0.5.0`, `mcp==1.30.0`, `fastapi==0.168.3`, `uvicorn==0.58.0`,
`coverage==7.13.5`. Transitive dependencies are resolved by pip within
crewAI's declared ranges. On musl/aarch64 the heavy extras cannot build
locally; GitHub Actions x86_64 Linux installs wheels and runs the full extras
suite.

Implications for lightweight deployment:
- crew + flow orchestration, tools, structured output, guardrails, async,
  routing, retries all work on the ~206 MB minimal set.
- CEL, MCP, streaming, rate-limit backoff, and the adapter's optional API are
  proven where their free extra packages are installed.
- LanceDB memory and Flow auto-memory are proven in CI (x86_64), not on the
  musl host. The adapter intentionally sets `_skip_auto_memory = True` to avoid
  implicit LanceDB/OpenAI memory; callers can still attach explicit memory.

## 5. All 40 offline workflow tests

### A. Core crews — OpenCode clone

1. `test_01_crew_two_agents_sequential` — 2 agents, 2 tasks, ≥2 provider calls
2. `test_02_task_context_chaining` — task output propagated as context to next task prompt
3. `test_03_expected_output_passthrough` — expected_output reaches provider request
4. `test_04_crew_async_kickoff` — `kickoff_async()` works
5. `test_05_crew_step_and_task_callbacks` — task callback + agent step_callback
6. `test_06_agent_max_iter_bounds_tool_loop` — `max_iter=2` bounds tool loop
7. `test_07_crew_verbose_and_name` — named/verbose crew runs
8. `test_08_single_agent_task_description_reaches_model` — task marker present in wire payload
9. `test_09_agent_role_and_backstory_in_prompt` — role/backstory composed into prompt
10. `test_10_crew_returns_usage_metadata` — token usage reported

### B. Tools + hierarchical — Gemini clone

11. `test_11_gemini_agent_tool_invocation` — ReAct action + observation round trip, tool executed
12. `test_12_gemini_tool_args_roundtrip` — schema-derived args reach the Python tool
13. `test_13_gemini_multiple_tools_selection` — `USE_TOOL` marker selects correct tool
14. `test_14_gemini_tool_exception_is_handled` — tool exception surfaces to agent, run completes
15. `test_15_gemini_hierarchical_process` — `Process.hierarchical` with `manager_agent`

### C. Structured output + guardrails — Meta Muse clone

16. `test_16_muse_output_pydantic` — `output_pydantic` populated
17. `test_17_muse_output_pydantic_nested` — nested model + list field
18. `test_18_muse_output_json_dict` — `output_json` → `result.json_dict`
19. `test_19_muse_guardrail_pass` — guardrail passes output through
20. `test_20_muse_guardrail_retry_then_pass` — failing guardrail retried then succeeds

### D. Flows (memory disabled: `_skip_auto_memory = True`)

21. `test_21_flow_start_then_listen`
22. `test_22_flow_router_branch` — `@router` Literal branch
23. `test_23_flow_or_listener` — `or_()`
24. `test_24_flow_and_listener` — `and_()`
25. `test_25_flow_dict_state_shared` — dict state, auto `id`
26. `test_26_flow_pydantic_state_with_llm` — `Flow[BaseModel]` state
27. `test_27_flow_async_kickoff` — async flow method + `kickoff_async()`
28. `test_28_flow_calls_crew` — crew inside a flow step
29. `test_29_flow_multiple_starts_both_run`
30. `test_30_flow_structured_state_roundtrip`

### E. Routing, robustness, integration

31. `test_31_llm_routing_custom_openai` — routes to native `OpenAICompletion`
32. `test_32_llm_routing_gemini_native` — routes to native `GeminiCompletion`
33. `test_33_llm_usage_tokens_counted` — token accounting
34. `test_34_llm_timeout_enforced` — per-request timeout raises
35. `test_35_llm_retries_on_500` — injected 500 retried once (2 calls, 1 error)
36. `test_36_llm_temperature_forwarded` — sampling params reach the wire
37. `test_37_concurrent_crews` — two crews in parallel threads
38. `test_38_agent_plain_call_no_tools` — no tools payload when agent has none
39. `test_39_crew_with_task_async_execution` — `async_execution=True` task across two providers
40. `test_40_end_to_end_flow_all_three_clones` — flow: Muse extraction → Gemini tool check → OpenCode summary; asserts all three clones called

## 6. Additional offline suites (separate from the 40)

### Extras tests — `harness/test_extras.py` (13 tests)

| # | Test | What it proves | Local musl | CI x86_64 |
|---|---|---|---|---|
| 41 | `test_41_cel_declarative_flow_expression_and_each_if` | `Flow.from_declaration` with CEL `expression`, `each`, `if` | pass | pass |
| 42 | `test_42_cel_invalid_expression_rejected_at_load` | invalid CEL rejected at load | pass | pass |
| 43 | `test_43_streaming_crew_yields_chunks` | `Crew(stream=True)` yields chunks + final result | pass | pass |
| 44 | `test_44_guardrail_exhaustion_raises` | guardrail failure after max retries raises | pass | pass |
| 45 | `test_45_rate_limit_429_retries_and_backoff` | HTTP 429 + `Retry-After` retried via BaseLLM wrapper | pass | pass |
| 46 | `test_46_rate_limit_helper_honors_retry_after_header` | `Retry-After` value honored | pass | pass |
| 47 | `test_47_rate_limit_helper_does_not_retry_non_throttle_errors` | non-throttle errors not retried | pass | pass |
| 48 | `test_48_rate_limit_helper_gives_up_after_three_attempts` | max 3 attempts, 2 waits | pass | pass |
| 49 | `test_49_mcp_stdio_discovery_and_tool_call` | real stdio MCP server discovery + tool call | pass | pass |
| 50 | `test_50_mcp_http_config_resolves_url_and_headers` | MCP HTTP config transport/headers | pass | pass |
| 51 | `test_51_lancedb_memory_remember_recall_forget` | LanceDB unified memory remember/recall/forget | skip (no lanceDB wheel) | pass |
| 52 | `test_52_flow_default_auto_memory_constructs_with_lancedb` | default Flow auto-memory uses `LanceDBStorage` | skip | pass |
| 53 | `test_53_flow_remember_recall_with_lancedb_memory` | Flow remember/recall with explicit LanceDB memory | skip | pass |

Local result in full-dev venv: 10 passed, 3 skipped. In CI extras job:
**13 passed** (24 passed together with the 11 adapter tests, 14.35 s).

### Adapter contract tests — `harness/test_adapter.py` (11 tests)

| # | Test | What it proves |
|---|---|---|
| 1 | `test_adapter_01_spec_validation_rejects_bad_references` | cycles and unknown agents rejected by spec validation |
| 2 | `test_adapter_02_missing_tool_or_llm_is_spec_error` | unresolved LLM/tool fail fast with `SpecError` |
| 3 | `test_adapter_03_conditional_cel_steps_run_or_skip` | CEL `when` steps run or skip and persist status |
| 4 | `test_adapter_04_offline_ecommerce_demo_runs_and_persists` | 3-step e-commerce flow succeeds and persists |
| 5 | `test_adapter_05_missing_template_variable_records_failed_run` | failed runs persist error; `raise_on_error` raises |
| 6 | `test_adapter_06_tool_registry_builds_crewai_tool_with_schema` | registry builds crewAI tool with pydantic schema |
| 7 | `test_adapter_07_local_store_roundtrip_and_invalid_run_id` | atomic local store round-trip + traversal rejection |
| 8 | `test_adapter_08_supabase_store_rest_contract_with_mock_transport` | Supabase REST contract via mocked HTTP transport |
| 9 | `test_adapter_09_mcp_config_env_expansion_and_missing_env` | `${ENV}` expansion in MCP headers; fail closed if unset |
| 10 | `test_adapter_10_fastapi_jobs_api_creates_and_serves_runs` | jobs API health/list/create/poll/404 lifecycle |
| 11 | `test_adapter_11_mcp_stdio_tool_runs_end_to_end` | MCP stdio server tool executes through adapter Flow/Crew |

Local result in full-dev venv: **11/11 passed**. Minimal venv: 7 passed,
4 skipped (tests 3, 9, 10, 11 require optional free extras).

### Coverage

`coverage run --source=vektorflow_crewai` over adapter + extras tests
(local full-dev venv and CI, identical):

| Module | Statements | Missed | Cover |
|---|---:|---:|---:|
| `vektorflow_crewai/__init__.py` | 6 | 0 | 100% |
| `vektorflow_crewai/adapter.py` | 236 | 35 | 85% |
| `vektorflow_crewai/api.py` | 42 | 1 | 98% |
| `vektorflow_crewai/errors.py` | 3 | 0 | 100% |
| `vektorflow_crewai/registry.py` | 61 | 7 | 89% |
| `vektorflow_crewai/spec.py` | 117 | 14 | 88% |
| `vektorflow_crewai/stores.py` | 100 | 9 | 91% |
| **Total** | **565** | **66** | **88%** |

## 7. VektorFlow adapter package (`vektorflow_crewai`)

A thin, free-only adapter that turns a declarative `WorkflowSpec` into a
crewAI `Flow` of single-agent `Crew`s, with optional CEL conditions, MCP
servers, deterministic tools, persistence, and a jobs API.

- **Declarative spec** (`spec.py`): `WorkflowSpec` contains `tools`,
  `mcp_servers`, `agents`, and `steps`. Validation rejects duplicate ids/names,
  undeclared tool/MCP references, unknown step dependencies, self-dependencies,
  and dependency cycles (Kahn's algorithm).
- **Flow compilation** (`adapter.py`): each step becomes a Flow method with
  `@start` (no dependencies) or `@listen(...)` (`and_` for multiple
  dependencies). Step descriptions and expected outputs support
  `${variable}` interpolation from inputs/state/prior step outputs. Context
  from dependency steps is appended to the task description. CEL `when`
  expressions are validated at adapter construction and evaluated per step;
  skipped steps are persisted as `skipped`.
- **Free-only memory policy**: compiled Flows set `_skip_auto_memory = True` so
  crewAI does not implicitly construct LanceDB/OpenAI memory. Users can still
  attach explicit free/local memory.
- **Tool registry** (`registry.py`): Python callables are exposed to crewAI as
  `Tool` objects with generated Pydantic argument schemas. Built-in offline
  e-commerce tools: `lookup_order`, `lookup_inventory`.
- **MCP support**: `McpServerSpec` supports stdio/http/sse; `${ENV_VAR}` in
  headers is expanded at runtime and raises `SpecError` if the variable is
  unset. Real stdio MCP is tested end-to-end through the adapter (test 11).
- **Persistence** (`stores.py`): `LocalRunStore` writes one atomic JSON file
  per run and rejects unsafe run ids. `SupabaseRunStore` is an optional
  free-tier Supabase REST adapter (`httpx`) with the expected SQL table shown
  in its docstring; its contract is verified with a mocked transport, not a
  live Supabase project.
- **Jobs API** (`api.py`, free FastAPI/uvicorn): `GET /health`,
  `GET /v1/workflows`, `POST /v1/workflows/{workflow}/runs` (202 + background
  run), `GET /v1/runs/{run_id}`. Reference implementation, not a hardened
  public gateway.
- **Packaging** (`pyproject.toml`): package `vektorflow-crewai==1.0.0` with
  optional extras `cel`, `mcp`, `api`, `all`.

### Offline e-commerce demo evidence

`examples/ecommerce_demo.py` compiled and ran
`ecommerce-order-triage` (`examples/ecommerce_spec.py`) against the loopback
OpenCode clone (no keys, no external network):

- Steps: `triage` → `stock_check` → `reply_draft`, all succeeded
- 5 requests to the mock backend, run duration 4.05 s, run id
  `20261220T131703Z-980eae536f`
- Triage and stock outputs carry tool results
  (`ORDER[mock-order_id]=shipped`, `STOCK[mock-sku]=12 available`); reply
  draft receives prior context
- Persisted under `examples/output/local_runs/` (gitignored) and recorded as
  evidence in `examples/output/ecommerce-demo-offline.json` (committed)

This is deterministic mock evidence, not a live model run.

## 8. Findings about crewAI 1.15.52

Full details and suggested upstream directions are in
`docs/UPSTREAM_FINDINGS.md`. Summary:

1. **Gemini tool use is prompt-based ReAct, not native function calling** in
   this version: the request carried no `tools` field; tool declarations were
   embedded in `systemInstruction` with `stopSequences: ["\nObservation:"]`.
2. **`step_callback` does not fire for a single-shot final answer** — only
   after a tool/iteration step.
3. **Hierarchical process rejects the manager in `agents`** — it must only be
   passed as `manager_agent`.
4. **Flows construct a LanceDB-backed memory unconditionally on init** unless
   the private `_skip_auto_memory` flag is set (or a memory object is
   supplied). Verified in CI that default Flow memory is a `LanceDBStorage`.
5. **Unknown model context window** logs a warning and assumes 8,192 tokens
   for custom model ids — pass `context_window_size` explicitly.
6. **Declarative CEL flows** work via `Flow.from_declaration` with `expression`,
   `each`, and `if`; invalid expressions are rejected at load (tests 41–42).
7. **Rate-limit retry helper** retries throttling errors up to 3 attempts and
   honors `Retry-After`; non-throttle errors are not retried. Verified against
   loopback 429 injection (tests 45–48).
8. **MCP integration** resolves stdio and HTTP configs and executes real MCP
   tools; confirmed through both raw crewAI tests (49–50) and the adapter (11).
9. Many deprecation warnings (`function_calling_llm`, `allow_code_execution`,
   `multimodal`, plus upstream `datetime.utcnow()` in memory code).
10. **Newer Gemini model ids route by pattern even when absent from hardcoded
    constants**: `gemini-3.5-flash-lite` routed to `GeminiCompletion` and
    passed basic + extended live smoke. On the API-key path with system
    instructions/tools, preflight token counting logs an approximate-count
    warning; actual API usage metadata still reports real token counts.
    `gemini-2.5-flash-lite` returned HTTP 404 ("no longer available to new
    users; use gemini-3.5-flash-lite").

## 9. Integration assessment for VektorFlow

Proven offline (mock) or in free-tier live smoke:
- **Flows** (`@start`/`@listen`/`@router`/`or_`/`and_`, async, multiple starts,
  Pydantic/dict state, CEL declarative conditions) map cleanly onto VektorFlow
  workflow orchestration; the adapter compiles specs to Flows and runs them.
- **Crew + Task** agent teams with per-backend LLM routing (OpenAI-compatible
  and native Gemini) and token accounting.
- **Tools** (Python registry with Pydantic schemas, prompt ReAct path, MCP
  stdio/http) and **structured output** (`output_pydantic`, `output_json`).
- **Robustness**: retries on 500/429 with `Retry-After`, guardrail
  retry/exhaustion, streaming chunks, timeouts, concurrency, async tasks.
- **Persistence and API**: local JSON run store, optional free-tier Supabase
  REST backend contract, optional FastAPI jobs app.
- **Memory**: LanceDB remember/recall/forget and Flow memory verified in CI
  when the free `lancedb` wheel is installable.
- MIT license; no paid dependency required.

Not yet proven / follow-up:
- Real Meta Model API (Muse `muse-spark-1.3`): official docs verified
  2026-12-20 (`https://api.meta.ai/v1`, Responses / Chat Completions /
  Messages endpoints). It is pay-as-you-go with no stated free tier
  ($1.25/1M input, $4.25/1M output for Muse Spark 1.3 Standard), so under the
  free-only default no live call was made and no paid fallback exists;
  `muse-clone` is an OpenAI-compatible loopback mock, not proof of live
  compatibility. See `docs/META_MODEL_API.md`. An opt-in paid mode
  (`live/smoke_free.py --provider meta --allow-paid-meta --max-cost-usd ...`)
  is implemented and gated off by default, awaiting spend approval and a
  `MODEL_API_KEY`; it has not been executed live.
- Live Supabase project against `SupabaseRunStore` (only mocked HTTP contract
  tested so far).
- Broader live-provider quality/cost matrix: free-tier smoke covers two free
  models (Gemini 3.5 Flash-Lite and OpenRouter `:free` GLM 5.3); no paid
  fallback allowed, and Gemini responses do not expose billing/cost.
- CLI/TUI, PDF/knowledge sources, spreadsheets, and qdrant memory backend are
  not exercised.
- LanceDB/Flow auto-memory cannot be exercised on the musl/aarch64 host; it
  runs in x86_64 CI. Keep the documented `_skip_auto_memory` workaround for
  minimal deployments until upstream provides a public opt-out.
- Pin `crewai==1.15.52` and install only needed extras in VektorFlow; keep
  telemetry opt-out env vars set.

## 10. Live free-tier smoke evidence (2026-12-20)

All live runs are **separate** from the 40 offline tests and use only
user-supplied free-tier keys, passed via environment or `--key-file`; no key
value is stored in the repo or results JSON. `live/smoke_free.py` rejects
OpenRouter model ids not ending in `:free`.

### Gemini — `gemini/gemini-3.5-flash-lite` (native `GeminiCompletion`)

| Run | Evidence | Result | Requests | Tokens | Latency | Retries |
|---|---|---:|---:|---:|---:|---:|
| Basic (5 scenarios) | `live/results/live-smoke-gemini-20261220T121511Z.json` | **5 / 5** | 7 | 940 | 5.02 s | 0 |
| Extended (8 scenarios) | `live/results/live-smoke-gemini-20261220T132933Z.json` | **8 / 8** | 12 | 1,324 (1,244 prompt + 80 completion) | 10.17 s | 0 |

Extended scenarios 6–8 all passed on attempt 1:
- `6_flow_start_listen` — 0.69 s, `result='FLOW'`
- `7_guardrail_retry_then_pass` — 1.36 s, guardrail called twice, `raw='GUARDED'`
- `8_adapter_two_step_flow` — 2.41 s, adapter Flow succeeded both steps and
  produced a sentence containing `ADAPTER`

Cost caveat: Gemini API responses expose token usage but not billing/cost.
Zero cost is not independently verifiable from the response; the key was
supplied as a free-tier AI Studio key and the script configures no paid
fallback or alternate model.

### OpenRouter — `:free` models (OpenAI-compatible route)

| Model | Run | Evidence | Result | Requests | Tokens | Latency | Cost check |
|---|---|---|---:|---:|---:|---:|---|
| `z-ai/glm-5.3:free` | Basic (5) | `live/results/live-smoke-openrouter-20261220T133527Z.json` | **5 / 5** | 7 | 1,382 | 20.16 s | preflight `usage.cost = 0` |
| `z-ai/glm-5.3:free` | Extended (8) | `live/results/live-smoke-openrouter-20261220T134012Z.json` | **8 / 8** | 12 | 2,018 | 35.0 s | preflight `usage.cost = 0` |
| `google/gemma-4-31b-it:free` | Basic attempt 1 | `live/results/live-smoke-openrouter-20261220T132301Z.json` | 4 / 5 | 6 | 730 | 175.84 s | n/a (older script) |
| `google/gemma-4-31b-it:free` | Basic attempt 2 | `live/results/live-smoke-openrouter-20261220T133359Z.json` | 4 / 5 | 5 | 559 | 205.43 s | preflight hit 429 |

- GLM extended run: 0 retries on all 8 scenarios; all 5 basic + 3 extended
  scenarios passed on attempt 1. Scenarios 6–8 took 4.66 s, 4.07 s, 5.34 s;
  guardrail retry called twice through the real provider.
- Cost check: before running scenarios, the script sends one tiny request with
  `usage.include = true` and reads `usage.cost` from the OpenRouter response.
  Both GLM runs reported `reported_cost_usd: 0` (`verified_zero_cost: true`).
  If a `:free` model reports non-zero cost, the script aborts with exit code 3
  and makes no further requests.
- `google/gemma-4-31b-it:free` was heavily rate-limited by the shared upstream
  free pool (HTTP 429 `Provider returned error` / `free-models-per-min`); the
  tool-call scenario failed after retries in both attempts while other
  scenarios eventually passed after retries. Those two JSON files are kept as
  honest free-tier quota evidence and are **not** counted as passing runs.
- Earlier direct API check had also shown `google/gemma-4-31b-it:free`
  returning `cost: 0`; `z-ai/glm-5.3:free` proved more reliable for the full
  suite and is now the script default.

## 11. Security, supply chain, and hardening

- **`pip-audit` (OSV)**: local audit of `requirements-min.txt` reported 0 known
  vulnerabilities across 73 reported dependencies; installed full-dev venv
  also reported no known vulnerabilities (`--skip-editable`). CI audits both
  `requirements-min.txt` and `requirements-extras.txt` and both reported
  **No known vulnerabilities found** (run `50632641078`).
- **No secrets in repo/results**: live JSON contains only key provenance
  (`user-supplied free-tier key (value not recorded)`), token usage, and
  provider cost metadata. `--key-file` and environment variables are the only
  key inputs.
- **Offline isolation**: all offline suites point at loopback mocks; telemetry
  env vars are set before importing crewAI.
- **Path safety**: `LocalRunStore` validates run ids with a restrictive regex;
  MCP `${ENV}` expansion fails closed when a referenced variable is missing.
- **Policies and docs**: `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, and
  `docs/UPSTREAM_FINDINGS.md` added.
- **Pinning rationale**: direct dependencies are version-pinned; hashes are
  not enforced across platforms because musl/aarch64 and glibc/x86_64 wheel
  sets differ. Single-target hash locking can be added later if desired.
- **Pages build**: `scripts/build_pages.py` renders `docs/REPORT.md` to the
  static styled `docs/index.html` using markdown-it-py (already present via
  `rich` in the minimal dependency set), no external service.

## 12. Repository publishing and CI

- **License**: MIT (`LICENSE`, copyright 2026 Wallace Joseph Thomas III /
  Vektor Software Systems). GitHub reports MIT after push.
- **CI** (`.github/workflows/ci.yml`): three jobs, all **passing** on commit
  `44214aa` (run `50632641078`):
  1. `40 offline tests (Python 3.12)` and `(Python 3.13)` — minimal bootstrap,
     40 passed in each.
  2. `Adapter + extras tests (x86_64, free extras)` — minimal bootstrap (40
     passed in 5.93 s), then extras install + adapter install, **24 passed in
     14.35 s** with all LanceDB tests, coverage report 88%.
  3. `Dependency audit (pip-audit / OSV)` — `requirements-min.txt` and
     `requirements-extras.txt` both clean.
- **Pages**: `docs/index.html` static report published from `main` `/docs` at
  https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/
  (Pages build succeeded for this push; update verification recorded in the
  repository history).
- **Release**: tagged `v1.0.0` with the release notes from `CHANGELOG.md`; the
  GitHub Release page is
  https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/releases/tag/v1.0.0
  (tag/release created after final docs verification).
- **Keys**: no API keys or tokens are stored in the repository. Live script
  keys are read from environment variables or a local `--key-file`.
