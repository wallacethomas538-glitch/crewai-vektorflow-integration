# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| `1.0.x` (current `main`) | Yes |
| Earlier commits | Best effort only |

## Reporting a vulnerability

Please do not open a public issue for a suspected vulnerability involving
credentials, data exposure, or unsafe execution. Report it privately to the
repository owner through GitHub's private vulnerability reporting for
`wallacethomas538-glitch/crewai-vektorflow-integration`, or by contacting the
maintainer directly. Include:

- affected file or workflow and version/commit;
- a minimal reproduction or proof of concept;
- impact assessment and any suggested fix.

This is a personal/small-team project, so response times are best effort; no
paid security service or bug bounty is offered.

## Security model and boundaries

- **Free-only:** no paid APIs, paid keys, paid fallbacks, or paid dependencies.
  Live smoke scripts accept only free-tier keys from the environment or
  `--key-file`, and the OpenRouter path rejects model ids not ending in
  `:free`.
- **No secrets in the repository:** API keys and tokens must never be committed
  or written to result JSON. `live/smoke_free.py` records only key provenance,
  token usage, and provider-reported cost metadata.
- **Offline tests use loopback only:** all 40 workflow tests and the adapter /
  extras tests run against `harness/mock_backends.py` on `127.0.0.1`; they make
  no external network calls when telemetry is disabled by `harness/conftest.py`.
- **Telemetry opt-out:** the harness sets `OTEL_SDK_DISABLED`,
  `CREWAI_DISABLE_TELEMETRY`, `CREWAI_DISABLE_TRACKING`,
  `CREWAI_TESTING`, and `CREWAI_DISABLE_VERSION_CHECK` before importing crewAI.
- **MCP / subprocess surface:** MCP stdio tests launch a local Python server
  under `tmp_path`; the adapter expands `${ENV_VAR}` placeholders only from the
  process environment and fails closed when a referenced variable is unset.
- **Run-store input validation:** `LocalRunStore` accepts only run ids matching
  `^[A-Za-z0-9][A-Za-z0-9_-]{0,100}$` so a run id cannot escape the store
  directory.
- **Supabase backend:** optional and free-tier only; credentials come from the
  caller/environment and are sent as `apikey`/`Authorization` headers to the
  configured REST endpoint. The contract is verified against a mocked HTTP
  transport, not a live project.

## Dependency audit

- `requirements-min.txt` was audited with `pip-audit` (OSV) during the
  2026-12-20 verification: **0 known vulnerabilities** found across the 73
  resolved dependencies reported by pip-audit.
- The installed minimal/full-dev environment (`/root/cvenv`) was audited with
  `pip-audit --skip-editable`: **no known vulnerabilities** found.
- `requirements-extras.txt` (LanceDB/CEL/MCP/FastAPI extras) is audited in CI
  on x86_64 Linux, where wheels are available; see the `dependency-audit` job
  in `.github/workflows/ci.yml`.
- Dependencies are version-pinned but not hash-locked because the project
  targets both musl/aarch64 (Android/Z2Term) and glibc/x86_64 (CI), whose wheel
  sets differ. Hash locking per platform can be added if a single deployment
  target is chosen.

## Known limitations

- The mock provider backends prove wire-format handling, not provider security.
- The `_skip_auto_memory = True` workaround in the adapter intentionally
  disables crewAI Flow's implicit LanceDB/OpenAI memory; callers that attach
  explicit memory are responsible for its LLM/embedder configuration staying
  free/local.
- Do not expose the FastAPI jobs app directly to the public internet without
  authentication, TLS, and request-size limits; the included app is a local
  reference implementation, not a hardened public gateway.
