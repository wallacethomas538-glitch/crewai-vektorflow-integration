# crewAI × VektorFlow — workflow integration tests + minimal dependency set

[![CI](https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/actions/workflows/ci.yml/badge.svg)](https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Offline integration test harness for evaluating
[crewAI](https://github.com/crewAIInc/crewAI) (pinned commit `bb07bbc`,
v1.15.52, MIT) as an orchestration layer for VektorFlow, sized to run on a
phone-class Linux environment (Z2Term / Alpine aarch64 / musl).

No fork: `scripts/bootstrap.sh` fetches upstream at the pinned commit and
installs only what is needed. Live smoke tests are optional and use
free-tier keys supplied through the environment; no key is stored in the repo.

## Status

- **40 / 40 workflow tests pass** with the minimal dependency set
  (80 packages, ~206 MB venv) on Alpine 3.21 aarch64 inside Z2Term —
  19.3 s.
- 0 paid API keys, 0 external network calls during the offline tests.
- All offline traffic goes to a loopback mock server (`harness/mock_backends.py`)
  that clones the wire formats of **OpenCode** (OpenAI-compatible), **Gemini**
  (native `generateContent`), and **Meta Muse** (OpenAI-compatible).
- **5 / 5 live free-tier smoke scenarios pass** (separate from the 40 mock
  tests, not added to that count) on `gemini/gemini-3.5-flash-lite` via the
  native Gemini provider: 7 LLM calls, 940 tokens, 5.02 s, no retries
  (2026-12-20). Cost is not reported by the Gemini API response; no paid
  fallback was configured.
- **MIT licensed** (`LICENSE`) and the **report is published on GitHub
  Pages**. The CI workflow (`.github/workflows/ci.yml`) is ready locally; it
  still needs the GitHub token's `Workflows: Read and write` permission before
  it can be pushed and verified.

Report: https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/

## Quick start

```sh
./scripts/bootstrap.sh
```

What it does:
1. sparse/filtered shallow clone of `crewAIInc/crewAI` at the pinned commit
   (skips the ~680 MB docs tree);
2. creates `.venv` and installs `requirements-min.txt` (74 pinned packages);
3. installs `lib/crewai-core`, `lib/cli`, `lib/crewai` editable with
   `--no-deps` (80 packages total, ~206 MB);
4. runs the 40 tests.

Environment overrides: `CREWAI_DIR` (source cache dir), `VENV_DIR` (default
`.venv`), `PYTHON` (default `python3`).

## Layout

```
harness/mock_backends.py       loopback mock of the 3 provider wire formats
harness/conftest.py            pytest fixtures + telemetry opt-out
harness/test_workflows.py      40 tests (crews, tools, hierarchical, structured
                               output, guardrails, flows, routing, robustness)
harness/run_tests.sh           run the suite from the repo root
requirements-min.txt           74 pinned third-party packages
scripts/bootstrap.sh           fetch upstream + venv + run tests
live/smoke_free.py             5-scenario live free-tier smoke (separate suite)
live/results/                  recorded live-run JSON evidence
docs/REPORT.md                 full report: results, findings, caveats
docs/index.html                styled GitHub Pages version of the report
LICENSE                        MIT
```

## Live free-tier smoke (separate from the 40 offline tests)

The 40 offline tests remain deterministic mock verification. The optional live
smoke runs 5 representative scenarios (raw LLM call, single-agent task, tool
call, structured output, two-agent crew) and records a separate
**live-verified** result. Never add live smoke counts to the 40/40 mock count.

```sh
# Gemini native provider (free-tier AI Studio key)
GEMINI_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider gemini --model gemini/gemini-3.5-flash-lite

# OpenRouter `:free` model (OpenAI-compatible route; non-`:free` ids rejected)
OPENROUTER_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider openrouter --model google/gemma-4-31b-it:free
```

Keys can also be passed with `--key-file PATH` instead of an env var; key
values are never written to the results JSON. The script retries transient
rate-limit/timeout errors with backoff, records attempts, latency and token
usage, and refuses non-`:free` OpenRouter models.

Recorded Gemini run: `live/results/live-smoke-gemini-20261220T121511Z.json`
(5/5 passed, 7 calls, 940 tokens, 5.02 s, 0 retries). The Gemini API response
used by the provider does not expose billing/cost, so zero cost cannot be
verified from the response alone; the key was supplied as a free-tier AI
Studio key and no paid fallback was used.

## What is tested

- **Core crews** (OpenCode clone): sequential multi-agent, task context
  chaining, expected_output propagation, async kickoff, callbacks, `max_iter`,
  prompt composition, token usage.
- **Tools + hierarchical** (Gemini clone): tool invocation via crewAI's
  prompt-based ReAct path, schema-derived args, multi-tool selection, tool
  exception handling, hierarchical process.
- **Structured output + guardrails** (Muse clone): `output_pydantic` (flat and
  nested), `output_json`, guardrail pass and retry-then-pass.
- **Flows**: `@start`/`@listen`/`@router`, `or_`/`and_`, dict and Pydantic
  state, async kickoff, crew inside a flow, multiple starts.
- **Integration**: LLM routing for custom OpenAI-compatible and native Gemini,
  retry on HTTP 500, timeout, sampling params, concurrent crews, async task
  execution, and an end-to-end flow exercising all three clones.

## Minimal dependency set — what was cut

Kept: pydantic stack, openai, google-genai, instructor, httpx, aiofiles,
aiosqlite, cryptography, portalocker, appdirs, numpy, PyJWT, PyYAML,
python-dotenv, json5/jsonref/json-repair, opentelemetry (imported at import
time), pytest.

Excluded on purpose (no musl/aarch64 wheels or not needed):

| Excluded | What you lose |
|---|---|
| `lancedb` | memory storage; **also blocks Flow construction** (auto-memory in `__init__`) |
| `qdrant-client` | alternative memory backend |
| `cel-python` / `google-re2` | CEL (`when=`) conditions in Flows |
| `pdfplumber` / `pdfminer.six` / `pillow` / `pypdfium2` | PDF knowledge sources |
| `mcp` | MCP tool integration |
| `openpyxl` | spreadsheet tools |
| `starlette`, `uvicorn`, `textual`, `typer`, … | CLI/TUI/HTTP extras |

Workaround used in tests: Flows set the private class flag
`_skip_auto_memory = True` because this host has no `lancedb` wheel and Flow
otherwise constructs a LanceDB-backed `Memory` unconditionally.

## Caveats (read before relying on this)

- The three provider clones are **deterministic API-shape mocks**, not live
  providers. They prove crewAI's routing, parsing, tool loops, flows, retries
  and structured-output handling — not model quality.
- **"Meta Muse"** could not be verified as a public API (web search was
  unavailable); it is treated as OpenAI-compatible.
- Gemini tool use in crewAI 1.15.52 is prompt-based ReAct, not native
  function calling.
- `step_callback` does not fire for a single-shot final answer (only after a
  tool/iteration step).
- Memory/RAG, MCP, CEL conditions, CLI/TUI and multi-provider live matrices
  are not covered by this suite. The live smoke covers only 5 scenarios on one
  Gemini model; it does not prove model quality across backends, and its cost
  is not reported by the API response.

## License

MIT — see `LICENSE`.

Full details: `docs/REPORT.md` or
https://wallacethomas538-glitch.github.io/crewai-vektorflow-integration/
