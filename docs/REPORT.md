# crewAI → VektorFlow Integration Test Report

Date: 2026-12-17 · Updated: 2026-12-20
Upstream repository: https://github.com/crewAIInc/crewAI.git
Upstream commit: `bb07bbc1418718aea632550b16b7ec3194f1f46e`
("fix(cli): reject non-finite values in flow JSON output (#10526)")
Upstream version: crewai 1.15.52 · License: MIT
No fork is maintained: upstream is fetched at the pinned commit by
`scripts/bootstrap.sh`.

## 1. Result summary

| Metric | Result |
|---|---|
| Offline test functions | 40 |
| Offline passed (minimal dependency set, Z2Term / Alpine aarch64) | **40 / 40** in 19.3 s |
| Offline passed (full dependency set, same host) | 40 / 40 (two runs: 48.7 s, 22.8 s) |
| Offline failed | 0 |
| Offline paid API keys used | 0 |
| External network calls during offline tests | 0 (loopback mock server only) |
| Minimal venv | 80 packages, 205.8 MB installed |
| Live free-tier smoke (separate from the 40) | **5 / 5** — Gemini 3.5 Flash-Lite, 7 calls, 940 tokens, 5.02 s, 0 retries (2026-12-20) |
| License | MIT (`LICENSE`) |
| CI | GitHub Actions: **passing**, 40 offline tests on Python 3.12 and 3.13 (run `50625221753`, commit `e7a557c`) |
| Report page | GitHub Pages live: https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/ |

Live smoke and the 40 mock tests are **separate counts**: 5 live scenarios are
not added to the 40/40 offline result.

Environment where the suite was built and run: Z2Term on Android 13 kernel
(`5.15.197-android13-... (z2term)`), aarch64, Alpine Linux 3.21.10 rootfs
(musl libc). This is an ordinary Linux userspace inside Z2Term's root
container — no app/APK conversion was involved or needed. Android's shared
storage is visible at `/sdcard`.

## 2. Layout

```
harness/
  mock_backends.py       loopback HTTP server cloning 3 provider wire formats
  conftest.py            fixtures (opencode_llm / muse_llm / gemini_llm), telemetry off
  test_workflows.py      the 40 offline tests
  run_tests.sh           runs pytest against the current venv
live/
  smoke_free.py          5-scenario live free-tier smoke (separate suite)
  results/               recorded live-run JSON evidence (no keys)
requirements-min.txt     74 pinned third-party packages (crewai itself not listed;
                         installed editable from the upstream clone)
scripts/bootstrap.sh     fetch upstream at pinned commit + build venv + run tests
.github/workflows/ci.yml GitHub Actions CI: 40 offline tests, Python 3.12/3.13
docs/REPORT.md           this report
docs/index.html          styled GitHub Pages version of this report
LICENSE                  MIT
```

Run the offline suite (40 tests):

```
./scripts/bootstrap.sh
```

or against an existing environment:

```
.venv/bin/python -m pytest -q harness/test_workflows.py -p no:cacheprovider
```

Run the separate live smoke (needs a free-tier key in the environment or
`--key-file`; never commit keys):

```
GEMINI_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider gemini --model gemini/gemini-3.5-flash-lite
```

Bootstrap details: upstream is fetched with a partial, sparse clone
(`--filter=blob:none`, sparse path `lib`), so it does not download the
~680 MB `docs/` tree of the upstream repo. Only the three workspace packages
are installed from it, `--no-deps`:

```
pip install --no-deps -e <src>/lib/crewai-core -e <src>/lib/cli -e <src>/lib/crewai
```

## 3. How the three provider clones work (and what they are NOT)

All three are **local deterministic clones of API wire formats**, not real
provider endpoints:

| Backend | Wire format cloned | How crewAI reaches it |
|---|---|---|
| OpenCode clone (`opencode-clone`) | OpenAI-compatible `POST /v1/chat/completions` | `LLM(model=..., custom_openai=True, base_url=...)` → native OpenAI provider |
| Gemini clone (`gemini-clone`) | Google `POST /v1beta/models/<m>:generateContent` | `LLM(model=..., provider="gemini", client_params={"http_options": {"base_url": ...}})` → native google-genai SDK |
| Meta Muse clone (`muse-clone`) | OpenAI-compatible `POST /v1/chat/completions` | same native OpenAI-compatible route with a distinct model id |

Caveats:

- **"Meta Muse"** could not be verified as a public model/API (web search was
  unavailable during the run, HTTP 402). `muse-clone` is implemented as an
  OpenAI-compatible clone only. If Muse has a distinct API shape, that part
  must be redone against its real docs.
- Responses are deterministic (schema-generated JSON for structured-output
  tests, ReAct lines for Gemini prompt tools, tool calls for native paths).
  This exercises crewAI's real routing, parsing, retries, flows and agent
  loops, but does **not** measure live-model quality.
- Telemetry is disabled by the harness via `OTEL_SDK_DISABLED`,
  `CREWAI_DISABLE_TELEMETRY`, `CREWAI_DISABLE_TRACKING`, `CREWAI_TESTING`.

## 4. Minimal dependency set (Android / Z2Term / Alpine)

audit method: fresh venv containing only the packages the harness and core
workflow paths need; installed crewai packages editable with `--no-deps`;
then ran the full 40-test suite.

Result: `requirements-min.txt` (74 pinned packages) + 3 editable crewai
packages = 80 packages, **205.8 MB**. 40/40 tests pass. (The "full" install
attempted first is 306.8 MB and still cannot install the heavy extras below.)

Packages needed at import time that are easy to miss:
`cryptography` (token manager), `portalocker`, `appdirs`, `numpy` (RAG core),
`opentelemetry-api`, `opentelemetry-sdk`,
`opentelemetry-exporter-otlp-proto-http` (telemetry is imported by
`crewai_core.auth.oauth2` even when disabled).

Deliberately excluded (and why):

| Package(s) | Feature lost |
|---|---|
| `lancedb` | Unified memory storage. **Also blocks Flow construction**: a Flow auto-creates a LanceDB-backed `Memory` in `__init__` unless `_skip_auto_memory = True` or a memory object is supplied. No musllinux/aarch64 wheel; needs Rust build. |
| `qdrant-client` | Alternative vector-store memory backend |
| `cel-python` (+ `google-re2`) | CEL expression conditions in Flows (`when=` style expressions). Not needed for decorator-based flows in the suite. `google-re2` has no musl wheel; in the earlier full venv a stdlib-`re` shim was used (not RE2, not for production). |
| `pdfplumber`, `pdfminer.six`, `pillow`, `pypdfium2` | PDF knowledge sources |
| `mcp` | MCP tool integration |
| `openpyxl` | Spreadsheet tools |
| `starlette`, `uvicorn`, `python-multipart`, `sse-starlette`, `httpx-sse`, `textual`, `typer`, … | crewai CLI / TUI / HTTP-server extras |

Implications for lightweight deployment:
- crew + flow orchestration, tools, structured output, guardrails, async,
  routing, retries all work on the 206 MB set on this host.
- Flow memory, knowledge/RAG, MCP, spreadsheets, CEL conditions, CLI/TUI were
  not exercised under the minimal set.
- The Flow auto-memory import is the one code-level coupling worth patching
  (or working around with `_skip_auto_memory = True`) if flows are used
  without lancedb.

## 5. All 40 tests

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
40. `test_40_end_to_end_flow_all_three_clones` — flow: Muse structured extraction → Gemini tool check → OpenCode summary; asserts all three clones were called

## 6. Findings about crewAI 1.15.52

1. **Gemini tool use is prompt-based ReAct, not native function calling** in
   this version: the request carried no `tools` field; tool declarations were
   embedded in `systemInstruction` with `stopSequences: ["\nObservation:"]`.
2. **`step_callback` does not fire for a single-shot final answer** — only
   after a tool/iteration step.
3. **Hierarchical process rejects the manager in `agents`** — it must only be
   passed as `manager_agent`.
4. **Flows construct a LanceDB-backed memory unconditionally on init** unless
   the private `_skip_auto_memory` flag is set (or a memory object is
   supplied). This is the main blocker for a lancedb-less install.
5. **Unknown model context window** logs a warning and assumes 8,192 tokens
   for custom model ids — pass `context_window_size` explicitly.
6. Many deprecation warnings (`function_calling_llm`, `allow_code_execution`,
   `multimodal`).
7. Provider routing worked as documented for both the custom OpenAI-compatible
   route and the native Gemini route without LiteLLM.
8. **Newer Gemini model ids route by pattern even when absent from hardcoded
   constants**: `gemini-3.5-flash-lite` is not in `GEMINI_MODELS` but routed to
   `GeminiCompletion` and passed all 5 live smoke scenarios. On the API-key
   path with system instructions/tools, preflight token counting logs an
   approximate-count warning because crewAI only calls the native
   `count_tokens` endpoint when there is no unsupported context; actual API
   usage metadata still reports real token counts (940 total in the smoke).
   `gemini-2.5-flash-lite` returned HTTP 404 ("no longer available to new
   users; use gemini-3.5-flash-lite").

## 7. Integration assessment for VektorFlow

Good structural fit (proven offline):
- **Flows** (`@start` / `@listen` / `@router` / `or_` / `and_`) map onto
  VektorFlow's workflow orchestration and background jobs.
- **Crew + Task** agent teams with per-backend LLM routing already verified.
- **Structured output** (`output_pydantic` / `output_json`) suits Supabase
  records.
- **Config-driven providers** — no code changes per backend, compatible with
  free/local OpenAI-compatible endpoints.
- MIT license; no paid dependency in the minimal set.

Not yet proven / follow-up:
- Flow memory, RAG/knowledge, persistence, MCP tools, CEL conditions,
  `crewai-tools`, CLI/TUI — blocked or untested under the minimal set.
- Broader live-provider evaluation: only the 5-scenario Gemini smoke has run
  so far; no Gemini vs OpenCode/Mewsa quality/cost matrix, no long-running
  rate-limit/quota measurement.
- "Meta Muse" API shape unverified.
- Pin `crewai==1.15.52` and install only needed extras in VektorFlow; set
  telemetry opt-out env vars.
- Consider a tiny patch (or documented flag) to skip auto-memory when
  `lancedb` is absent.

## 8. Live free-tier smoke (2026-12-20)

A separate 5-scenario live smoke was run through the native Gemini provider
using a user-supplied Google AI Studio key (`GEMINI_API_KEY`, not stored in
the repo; passed locally via `--key-file`).

- Model: `gemini/gemini-3.5-flash-lite` (resolved to `gemini-3.5-flash-lite`)
- Result: **5 / 5 passed**, 0 retries, 7 LLM requests, 940 tokens
  (885 prompt + 55 completion), 5.02 s total
- Evidence: `live/results/live-smoke-gemini-20261220T121511Z.json`

| Scenario | Result | Time | Evidence |
|---|---|---|---|
| 1_raw_llm_call | PASS | 0.76 s | `reply='PONG'` |
| 2_single_agent_task | PASS | 0.78 s | `raw='42'` |
| 3_tool_call | PASS | 1.33 s | `tool_invoked=['17+25']`, `raw='42'` |
| 4_structured_output | PASS | 0.92 s | `{'city': 'Paris', 'temp_c': 21}` |
| 5_two_agent_crew | PASS | 1.23 s | `t1='Paris'`, final one-sentence answer |

Caveats:
- This proves these 5 workflows work against a real Gemini endpoint through
  crewAI's `GeminiCompletion` path; it does not add to the 40/40 mock count.
- The Gemini API responses expose token usage but not billing/cost. Zero cost
  is not independently verifiable from the response; the key was supplied as
  a free-tier AI Studio key and the script has no paid fallback. Confirm the
  Google project has no billing enabled if a hard zero-cost guarantee is
  needed.
- The script rejects OpenRouter model ids not ending in `:free`; it was not
  run against OpenRouter in this batch.
- Preflight token-count warnings on the API-key path with system
  instructions/tools are expected (approximate estimate); actual token usage
  is tracked from API usage metadata.

## 9. Repository publishing

- **License**: MIT (`LICENSE`, copyright 2026 Wallace Joseph Thomas III /
  VektorFlow AI Systems). GitHub reports MIT after push.
- **CI**: `.github/workflows/ci.yml` runs `scripts/bootstrap.sh` (pinned
  sparse crewAI fetch + minimal dependency install + 40 offline tests) on
  push, pull request and manual dispatch, for Python 3.12 and 3.13. Why not
  3.10/3.11: `numpy==2.5.5` requires Python >= 3.12; crewAI itself requires
  >=3.10,<3.14. **Verified passing** on GitHub Actions run `50625221753`
  (commit `e7a557c`): both the Python 3.12 and Python 3.13 jobs succeeded.
- **Pages**: `docs/index.html` is the styled report page, live at
  https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/
  (served from the repository's `/docs` path; GitHub Pages build succeeded).
  The Markdown source remains `docs/REPORT.md`.
- **Keys**: no API keys or tokens are stored in the repository. The live
  script reads keys from environment variables or a local `--key-file`.
