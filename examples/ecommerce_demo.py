#!/usr/bin/env python3
"""Run the e-commerce demo fully offline against the loopback provider clone.

This is deterministic mock evidence (not a live model run). It proves the
VektorFlow adapter compiles the spec to crewAI Flow, runs each agent/tool step
through crewAI's OpenAI-compatible path, and persists a run record.

Usage:
    /root/cvenv-min/bin/python examples/ecommerce_demo.py \
        [--out examples/output/ecommerce-demo-offline.json]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "harness") not in sys.path:
    sys.path.insert(0, str(ROOT / "harness"))

for _key in (
    "OTEL_SDK_DISABLED",
    "CREWAI_DISABLE_TELEMETRY",
    "CREWAI_DISABLE_TRACKING",
    "CREWAI_DISABLE_VERSION_CHECK",
    "CREWAI_TESTING",
):
    os.environ.setdefault(_key, "true")

import mock_backends  # noqa: E402
from crewai import LLM  # noqa: E402

from examples.ecommerce_spec import (  # noqa: E402
    build_ecommerce_registry,
    build_ecommerce_spec,
)
from vektorflow_crewai import LocalRunStore, VektorFlowAdapter  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out",
        default=str(ROOT / "examples" / "output" / "ecommerce-demo-offline.json"),
    )
    args = parser.parse_args()

    server, base = mock_backends.start(0)
    try:
        llm = LLM(
            model="opencode-clone",
            custom_openai=True,
            base_url=f"{base}/v1",
            api_key="sk-mock-not-a-real-key",
            temperature=0.0,
        )
        spec = build_ecommerce_spec()
        store = LocalRunStore(ROOT / "examples" / "output" / "local_runs")
        adapter = VektorFlowAdapter(
            spec,
            registry=build_ecommerce_registry(),
            llms={"default": llm},
            store=store,
        )
        record = adapter.run(
            {
                "order_id": "VF-1001",
                "customer_name": "Alex",
                "sku": "SKU-42",
            }
        )
    finally:
        server.shutdown()
        server.server_close()

    evidence = {
        "kind": "offline-adapter-demo",
        "verification": "offline-deterministic-mock",
        "note": (
            "Runs through loopback clones of OpenAI-compatible APIs. Proves "
            "adapter/orchestration/tool wiring, not live model quality."
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workflow": spec.name,
        "workflow_version": spec.version,
        "requests_to_mock_backend": len(mock_backends.STATE.requests),
        "run": record.model_dump(mode="json"),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(
        f"workflow={record.workflow} status={record.status} "
        f"steps={[(s['id'], s['status']) for s in record.steps]}"
    )
    print(f"mock_requests={evidence['requests_to_mock_backend']}")
    print("final_output:", str(record.final_output)[:160])
    print("saved:", out)
    return 0 if record.status == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
