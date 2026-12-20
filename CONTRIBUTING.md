# Contributing

Thanks for considering a contribution. This project evaluates and wraps
crewAI for VektorFlow under a strict free-only and honest-evidence policy.

## Ground rules

1. **Free-only:** no paid APIs, paid keys, paid services, paid dependencies, or
   paid fallbacks. If a capability is unavailable on a free tier, degrade
   gracefully and document it instead of silently spending money. Ask the
   maintainer before adding anything with unknown or potential cost.
2. **No fork of crewAI:** fetch upstream at the pinned commit
   `bb07bbc1418718aea632550b16b7ec3194f1f46e` through `scripts/bootstrap.sh`.
   Report upstream findings in `docs/UPSTREAM_FINDINGS.md`; do not vendor a
   modified crewAI tree.
3. **Never commit secrets.** Keys come from environment variables or a local
   `--key-file`; result JSON must contain no key values. Do not paste keys into
   issues, logs, or test fixtures.
4. **Never merge test counts.** Offline workflow tests are 40 deterministic
   mock tests. Adapter tests, extras tests (CEL/MCP/LanceDB/streaming/retries),
   and live free-tier smoke runs are separate counts. Live results must remain
   labelled `live-verified` and never be added to the mock 40/40.
5. **Keep domains separate:** do not mix credentials, code, or histories from
   unrelated repositories or domains.

## Local setup

Minimal offline suite (40 tests, works on Alpine/musl/aarch64):

```sh
./scripts/bootstrap.sh
```

Full adapter + extras suite (x86_64 Linux recommended for LanceDB wheels):

```sh
./scripts/bootstrap_extras.sh
```

Run individual suites against an existing venv:

```sh
.venv/bin/python -m pytest -q harness/test_workflows.py -p no:cacheprovider  # 40 offline
.venv/bin/python -m pytest -q harness/test_adapter.py  -p no:cacheprovider  # adapter contract
.venv/bin/python -m pytest -q harness/test_extras.py   -p no:cacheprovider  # extras (3 LanceDB skips without lancedb)
```

Run the offline e-commerce adapter demo (mock provider, no keys):

```sh
.venv/bin/python examples/ecommerce_demo.py
```

Run live free-tier smoke only when you have your own free-tier key:

```sh
GEMINI_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider gemini --model gemini/gemini-3.5-flash-lite --suite extended
OPENROUTER_API_KEY=... .venv/bin/python live/smoke_free.py \
  --provider openrouter --model z-ai/glm-5.3:free
```

## What to check before opening a pull request

- All 40 offline tests pass on the minimal dependency set (`./scripts/bootstrap.sh`).
- Adapter and extras tests pass where the free extras are installable
  (`./scripts/bootstrap_extras.sh` on x86_64).
- New behavior has tests; keep the live smoke separate from offline tests.
- `pip-audit` reports no new known vulnerabilities in `requirements-min.txt`
  and `requirements-extras.txt`.
- Docs/reports are updated with exact verified results; never claim something
  passed or was delivered unless it was actually observed.

## Code style

- Python 3.12+, `from __future__ import annotations`, type hints on public
  functions and classes.
- Keep the adapter import-light: core modules (`spec.py`, `registry.py`,
  `stores.py`, `adapter.py`) may import crewAI/pydantic/httpx, while CEL, MCP,
  and FastAPI are lazy-imported optional extras.
- Error messages should be actionable and must not include secret values.
- Preserve existing working behavior and offline compatibility.
