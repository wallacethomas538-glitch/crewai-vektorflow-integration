# Upstream findings — crewAI 1.15.52 (`bb07bbc`)

These findings were observed while evaluating crewAI at pinned commit
`bb07bbc1418718aea632550b16b7ec3194f1f46e` (v1.15.52). No fork is maintained
and no upstream issue/PR is claimed to have been filed; this page keeps the
evidence ready for reporting upstream or re-checking after upgrades.

## 1. Flow auto-creates LanceDB/OpenAI memory in `__init__`

**Observed:** Constructing any `Flow` subclass without a `memory` attribute
creates `Memory(root_scope="/flow/<name>")` (`flow/runtime/__init__.py` around
line 913). `Memory` defaults to `storage="lancedb"` and embedder `None`
(OpenAI embeddings when first used), so a free-only or minimal install without
`lancedb` cannot even construct a Flow. The harness and adapter work around it
with the private class flag `_skip_auto_memory = True`.

**Impact for VektorFlow:** blocks lightweight Flow deployments without
LanceDB and risks implicit paid OpenAI calls if default memory is exercised.

**Suggested upstream direction:** make auto-memory opt-in, or guard it with a
public flag / configuration that degrades cleanly when optional memory extras
are not installed.

**Evidence:** `harness/test_workflows.py` flow tests set
`_skip_auto_memory = True`; `harness/test_extras.py::test_52_*` asserts default
Flow auto-memory builds a `LanceDBStorage` when `lancedb` is present;
`vektorflow_crewai/adapter.py` sets `_skip_auto_memory = True` intentionally.

## 2. Gemini tool use is prompt-based ReAct, not native function calling

**Observed:** With the native Gemini provider, the `generateContent` request
did not include native `tools`/function declarations; tool definitions were
embedded in `systemInstruction` with `stopSequences: ["\nObservation:"]`, and
crewAI parsed `Thought`/`Action`/`Action Input`/`Observation` text. This is
covered by the Gemini tool tests and the live Gemini smoke `3_tool_call`.

**Impact:** behavior differs from native function calling (e.g. reliability,
parallel calls, structured arguments), and the new model id path can log
approximate token-count warnings on the API-key path with system
instructions/tools.

**Suggested upstream direction:** document clearly that Gemini's path is
prompt-based ReAct in 1.15.x, and consider native function-calling support or
an opt-in mode.

## 3. `step_callback` does not fire for single-shot final answers

**Observed:** In the offline suite, `agent.step_callback` fires only after a
tool/iteration step, not after a single-shot final response. Tests assert the
callback behavior for tool iterations; callers expecting one callback per
LLM/task completion may miss the final step.

**Suggested upstream direction:** document the exact callback trigger points
or emit a final-step callback consistently.

## 4. Hierarchical process rejects the manager in `agents`

**Observed:** `Process.hierarchical` requires the manager to be passed only as
`manager_agent`; including it in `agents` is rejected. The harness follows
that contract in `test_15_gemini_hierarchical_process`.

**Suggested upstream direction:** improve the validation error to state this
explicitly, or accept/ignore a duplicate manager in `agents`.

## 5. Unknown custom model ids assume an 8,192-token context window

**Observed:** Custom model ids such as `opencode-clone`, `muse-clone`, and
non-catalog Gemini ids log approximate token counting and assume 8,192 tokens
(6,963 usable); `context_window_size` must be passed explicitly to silence the
estimate. Newer Gemini ids (`gemini-3.5-flash-lite`) route by pattern despite
not being in the hardcoded model list; `gemini-2.5-flash-lite` returned HTTP
404 from the live API ("no longer available to new users; use
gemini-3.5-flash-lite").

**Suggested upstream direction:** improve model catalog/context-window
discovery or documentation for newer ids and custom endpoints.

## 6. Rate-limit retry layer and HTTP 429 behavior

**Observed:** `crewai.llms.retry.run_with_rate_limit_retry` retries throttling
errors up to 3 attempts and honors a `Retry-After` header; non-throttle errors
are not retried by that helper. The loopback mock's 429 injection verifies
this behavior deterministically without live keys. On live OpenRouter
`:free`, shared-pool HTTP 429s were common for
`google/gemma-4-31b-it:free`, while `z-ai/glm-5.3:free` passed 5/5 with
`usage.cost = 0` reported in the preflight response.

**Suggested upstream direction:** no defect identified; documentation could
clarify the interaction between SDK-level retries and the BaseLLM retry wrapper.

## Reproducing the findings offline

```sh
./scripts/bootstrap.sh
.venv/bin/python -m pytest -q harness/test_workflows.py -p no:cacheprovider
# On x86_64 with free extras:
./scripts/bootstrap_extras.sh
```
