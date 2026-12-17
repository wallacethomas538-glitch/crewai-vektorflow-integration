# crewAI × VektorFlow — workflow integration tests + minimal dependency set

Offline integration test harness for evaluating
[crewAI](https://github.com/crewAIInc/crewAI) (pinned commit `bb07bbc`,
v1.15.52, MIT) as an orchestration layer for VektorFlow, sized to run on a
phone-class Linux environment (Z2Term / Alpine aarch64 / musl).

No fork: `scripts/bootstrap.sh` fetches upstream at the pinned commit and
installs only what is needed.

## Status

- **40 / 40 workflow tests pass** with the minimal dependency set
  (80 packages, ~206 MB venv) on Alpine 3.21 aarch64 inside Z2Term —
  19.3 s.
- 0 paid API keys, 0 external network calls during tests.
- All traffic goes to a loopback mock server (`harness/mock_backends.py`) that
  clones the wire formats of **OpenCode** (OpenAI-compatible), **Gemini**
  (native `generateContent`), and **Meta Muse** (OpenAI-compatible).

## Quick start

```sh
./scripts/bootstrap.sh
```

What it does:
1. sparse/filtered shallow clone of `crewAIInc/crewAI` at the pinned commit
   (skips the ~680 MB docs tree);
2. creates `.venv` and installs `requirements-min.txt` (77 pinned packages);
3. installs `lib/crewai-core`, `lib/cli`, `lib/crewai` editable with
   `--no-deps` (80 packages total, ~206 MB);
4. runs the 40 tests.

Environment overrides: `CREWAI_DIR` (source cache dir), `VENV_DIR` (default
`.venv`), `PYTHON` (default `python3`).

## Layout

```
harness/mock_backends.py   loopback mock of the 3 provider wire formats
harness/conftest.py        pytest fixtures + telemetry opt-out
harness/test_workflows.py  40 tests (crews, tools, hierarchical, structured
                           output, guardrails, flows, routing, robustness)
harness/run_tests.sh       run the suite from the repo root
requirements-min.txt       77 pinned third-party packages
scripts/bootstrap.sh       fetch upstream + venv + run tests
docs/REPORT.md             full report: results, findings, caveats
```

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
- Memory/RAG, MCP, CEL conditions, CLI/TUI and live endpoints are not covered
  by this suite.

Full details: `docs/REPORT.md`.
