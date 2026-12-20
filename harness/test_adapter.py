"""Contract tests for the thin vektorflow_crewai adapter package."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mock_backends
from crewai import LLM
from pydantic import ValidationError

from vektorflow_crewai import (
    AdapterError,
    LocalRunStore,
    SpecError,
    SupabaseRunStore,
    ToolRegistry,
    VektorFlowAdapter,
    WorkflowSpec,
)
from vektorflow_crewai.errors import SpecError as _SpecError
from vektorflow_crewai.stores import RunRecord

from examples.ecommerce_spec import (
    build_ecommerce_registry,
    build_ecommerce_spec,
)


def _llm(base_url: str) -> LLM:
    return LLM(
        model="opencode-clone",
        custom_openai=True,
        base_url=f"{base_url}/v1",
        api_key="sk-mock-not-a-real-key",
        temperature=0.0,
    )


def test_adapter_01_spec_validation_rejects_bad_references():
    with pytest.raises(ValidationError, match="cycle"):
        WorkflowSpec.model_validate(
            {
                "name": "cycle",
                "agents": [
                    {
                        "id": "a",
                        "role": "r",
                        "goal": "g",
                        "backstory": "b",
                    }
                ],
                "steps": [
                    {
                        "id": "one",
                        "agent": "a",
                        "description": "d",
                        "expected_output": "e",
                        "depends_on": ["two"],
                    },
                    {
                        "id": "two",
                        "agent": "a",
                        "description": "d",
                        "expected_output": "e",
                        "depends_on": ["one"],
                    },
                ],
            }
        )
    with pytest.raises(ValidationError, match="unknown agent"):
        WorkflowSpec.model_validate(
            {
                "name": "bad-agent",
                "agents": [
                    {"id": "a", "role": "r", "goal": "g", "backstory": "b"}
                ],
                "steps": [
                    {
                        "id": "one",
                        "agent": "missing",
                        "description": "d",
                        "expected_output": "e",
                    }
                ],
            }
        )


def test_adapter_02_missing_tool_or_llm_is_spec_error(mock_server):
    spec = build_ecommerce_spec()
    with pytest.raises(SpecError, match="requires llm key"):
        VektorFlowAdapter(spec, registry=build_ecommerce_registry(), llms={})
    with pytest.raises(SpecError, match="not registered"):
        VektorFlowAdapter(
            spec,
            registry=ToolRegistry(),
            llms={"default": _llm(mock_server)},
        )


def test_adapter_03_conditional_cel_steps_run_or_skip(mock_server, tmp_path):
    pytest.importorskip("celpy", reason="cel-python not installed")
    spec = {
        "name": "conditional-flow",
        "version": "1.0.0",
        "tools": [
            {"name": "lookup_order", "description": "lookup order"},
        ],
        "agents": [
            {
                "id": "worker",
                "role": "Worker",
                "goal": "Run step",
                "backstory": "b",
                "llm": "default",
                "tools": ["lookup_order"],
            }
        ],
        "steps": [
            {
                "id": "triage",
                "agent": "worker",
                "description": "Triage order ${order_id}",
                "expected_output": "summary",
            },
            {
                "id": "stock",
                "agent": "worker",
                "depends_on": ["triage"],
                "when": "outputs.triage.contains('opencode')",
                "description": "Check stock for ${sku}",
                "expected_output": "stock",
            },
            {
                "id": "reply",
                "agent": "worker",
                "depends_on": ["stock"],
                "when": "outputs.stock.contains('IMPOSSIBLE')",
                "description": "Write reply for ${order_id}",
                "expected_output": "reply",
            },
        ],
    }
    store = LocalRunStore(tmp_path / "runs")
    adapter = VektorFlowAdapter(
        spec,
        registry=build_ecommerce_registry(),
        llms={"default": _llm(mock_server)},
        store=store,
    )
    record = adapter.run({"order_id": "VF-9", "sku": "SKU-9"})
    assert record.status == "succeeded"
    statuses = {step["id"]: step["status"] for step in record.steps}
    assert statuses == {"triage": "succeeded", "stock": "succeeded", "reply": "skipped"}
    assert record.outputs["reply"] is None
    assert record.final_output == record.outputs["stock"]


def test_adapter_04_offline_ecommerce_demo_runs_and_persists(mock_server, tmp_path):
    spec = build_ecommerce_spec()
    store = LocalRunStore(tmp_path / "ecommerce_runs")
    adapter = VektorFlowAdapter(
        spec,
        registry=build_ecommerce_registry(),
        llms={"default": _llm(mock_server)},
        store=store,
    )
    record = adapter.run({"order_id": "VF-1001", "customer_name": "Alex", "sku": "SKU-42"})
    assert record.status == "succeeded"
    assert [s["id"] for s in record.steps] == ["triage", "stock_check", "reply_draft"]
    assert all(s["status"] == "succeeded" for s in record.steps)
    assert "ORDER[mock-order_id]=shipped" in record.outputs["triage"]
    assert "STOCK[mock-sku]=12 available" in record.outputs["stock_check"]
    assert "Alex" in record.outputs["reply_draft"]
    assert record.run_id in {r.run_id for r in store.list_runs()}
    loaded = store.get(record.run_id)
    assert loaded is not None and loaded.final_output == record.final_output


def test_adapter_05_missing_template_variable_records_failed_run(mock_server, tmp_path):
    spec = {
        "name": "missing-template",
        "agents": [
            {"id": "a", "role": "r", "goal": "g", "backstory": "b", "llm": "default"}
        ],
        "steps": [
            {
                "id": "one",
                "agent": "a",
                "description": "Use ${does_not_exist}",
                "expected_output": "e",
            }
        ],
    }
    adapter = VektorFlowAdapter(
        spec,
        llms={"default": _llm(mock_server)},
        store=LocalRunStore(tmp_path / "runs"),
    )
    record = adapter.run({})
    assert record.status == "failed"
    assert "unresolved template variable" in (record.error or "")
    with pytest.raises(AdapterError, match="unresolved template variable"):
        adapter.run({}, raise_on_error=True)


def test_adapter_06_tool_registry_builds_crewai_tool_with_schema():
    registry = build_ecommerce_registry()
    tool = registry.build("lookup_inventory")
    assert tool.name == "lookup_inventory"
    assert "Available" in tool.description or "stock" in tool.description.lower()
    assert tool.run(sku="SKU-42") == "STOCK[SKU-42]=12 available, warehouse=EU-1"


def test_adapter_07_local_store_roundtrip_and_invalid_run_id(tmp_path):
    store = LocalRunStore(tmp_path / "runs")
    record = RunRecord(
        run_id="run-123",
        workflow="wf",
        status="succeeded",
        inputs={"a": 1},
        outputs={"x": "y"},
        final_output="y",
    )
    store.save(record)
    got = store.get("run-123")
    assert got is not None
    assert got.model_dump(mode="json") == record.model_dump(mode="json")
    assert store.get("missing") is None
    assert [r.run_id for r in store.list_runs()] == ["run-123"]
    with pytest.raises(AdapterError, match="invalid run_id"):
        store.get("../escape")


def test_adapter_08_supabase_store_rest_contract_with_mock_transport():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            return httpx.Response(201, json=[{"run_id": "r1"}])
        if request.method == "GET" and "run_id=eq." in str(request.url):
            return httpx.Response(
                200,
                json=[{"data": _record_payload("r1")}],
            )
        return httpx.Response(200, json=[{"data": _record_payload("r1")}])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    store = SupabaseRunStore(
        "https://project.supabase.co",
        "test-service-key",
        client=client,
    )
    record = RunRecord(
        run_id="r1",
        workflow="wf",
        status="succeeded",
        outputs={"x": "y"},
        final_output="y",
    )
    store.save(record)
    assert seen[-1].method == "POST"
    assert str(seen[-1].url) == (
        "https://project.supabase.co/rest/v1/workflow_runs?on_conflict=run_id"
    )
    assert seen[-1].headers["apikey"] == "test-service-key"
    assert seen[-1].headers["authorization"] == "Bearer test-service-key"
    body = json.loads(seen[-1].content)
    assert body["run_id"] == "r1"
    assert body["data"]["status"] == "succeeded"

    got = store.get("r1")
    assert got is not None and got.run_id == "r1"
    listed = store.list_runs(limit=5)
    assert listed and listed[0].run_id == "r1"
    client.close()


def _record_payload(run_id: str) -> dict:
    return RunRecord(
        run_id=run_id,
        workflow="wf",
        status="succeeded",
        outputs={"x": "y"},
        final_output="y",
    ).model_dump(mode="json")


def test_adapter_09_mcp_config_env_expansion_and_missing_env(tmp_path, mock_server):
    pytest.importorskip("mcp", reason="mcp not installed")
    os.environ["VF_MCP_TEST_TOKEN"] = "secret-value-not-in-repo"
    try:
        spec = {
            "name": "mcp-expand",
            "mcp_servers": {
                "remote": {
                    "transport": "http",
                    "url": "http://127.0.0.1:9999/mcp",
                    "headers": {"Authorization": "Bearer ${VF_MCP_TEST_TOKEN}"},
                }
            },
            "agents": [
                {
                    "id": "a",
                    "role": "r",
                    "goal": "g",
                    "backstory": "b",
                    "llm": "default",
                    "mcps": ["remote"],
                }
            ],
            "steps": [
                {
                    "id": "one",
                    "agent": "a",
                    "description": "d",
                    "expected_output": "e",
                }
            ],
        }
        adapter = VektorFlowAdapter(spec, llms={"default": _llm(mock_server)})
        agent = adapter.spec.agents[0]
        configs = adapter._mcp_configs_for(agent)
        assert len(configs) == 1
        assert configs[0].url == "http://127.0.0.1:9999/mcp"
        assert configs[0].headers == {
            "Authorization": "Bearer secret-value-not-in-repo"
        }

        spec["mcp_servers"]["remote"]["headers"] = {
            "Authorization": "Bearer ${VF_MISSING_MCP_TOKEN}"
        }
        adapter2 = VektorFlowAdapter(spec, llms={"default": _llm(mock_server)})
        with pytest.raises(_SpecError, match="unset environment variable"):
            adapter2._mcp_configs_for(adapter2.spec.agents[0])
    finally:
        os.environ.pop("VF_MCP_TEST_TOKEN", None)


def test_adapter_11_mcp_stdio_tool_runs_end_to_end(mock_server, tmp_path):
    pytest.importorskip("mcp", reason="mcp not installed")
    script = tmp_path / "vf_mcp_server.py"
    script.write_text(
        "from mcp.server.fastmcp import FastMCP\n"
        "mcp = FastMCP('vf-test')\n"
        "@mcp.tool()\n"
        "def check_stock(sku: str) -> str:\n"
        "    '''Return stock availability for a SKU.'''\n"
        "    return f'STOCK[{sku}]=7'\n"
        "if __name__ == '__main__':\n"
        "    mcp.run(transport='stdio')\n",
        encoding="utf-8",
    )
    spec = {
        "name": "mcp-adapter-flow",
        "mcp_servers": {
            "stock": {
                "transport": "stdio",
                "command": sys.executable,
                "args": [str(script)],
            }
        },
        "agents": [
            {
                "id": "stock_agent",
                "role": "Stock Agent",
                "goal": "Check stock through MCP",
                "backstory": "b",
                "llm": "default",
                "mcps": ["stock"],
                "max_iter": 3,
            }
        ],
        "steps": [
            {
                "id": "check",
                "agent": "stock_agent",
                "description": "USE_TOOL:check_stock Check stock for SKU-42",
                "expected_output": "stock availability",
            }
        ],
    }
    adapter = VektorFlowAdapter(
        spec,
        llms={"default": _llm(mock_server)},
        store=LocalRunStore(tmp_path / "mcp_runs"),
    )
    record = adapter.run({})
    assert record.status == "succeeded", record.error
    assert "STOCK[mock-sku]=7" in record.outputs["check"]
    assert record.steps[0]["status"] == "succeeded"


def test_adapter_10_fastapi_jobs_api_creates_and_serves_runs(mock_server, tmp_path):
    pytest.importorskip("fastapi", reason="fastapi not installed")
    from fastapi.testclient import TestClient
    from vektorflow_crewai.api import create_app

    spec = build_ecommerce_spec()
    store = LocalRunStore(tmp_path / "api_runs")
    adapter = VektorFlowAdapter(
        spec,
        registry=build_ecommerce_registry(),
        llms={"default": _llm(mock_server)},
        store=store,
    )
    app = create_app(adapter, store)
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"
        workflows = client.get("/v1/workflows").json()["workflows"]
        assert workflows[0]["name"] == "ecommerce-order-triage"
        response = client.post(
            f"/v1/workflows/{spec.name}/runs",
            json={"inputs": {"order_id": "VF-200", "customer_name": "Sam", "sku": "SKU-7"}},
        )
        assert response.status_code == 202
        body = response.json()
        run_id = body["run_id"]
        deadline = time.time() + 30
        record = None
        while time.time() < deadline:
            current = client.get(f"/v1/runs/{run_id}")
            assert current.status_code == 200
            record = current.json()
            if record["status"] in {"succeeded", "failed"}:
                break
            time.sleep(0.1)
        assert record is not None
        assert record["status"] == "succeeded", record.get("error")
        assert record["outputs"]["reply_draft"]
        assert client.post("/v1/workflows/nope/runs", json={"inputs": {}}).status_code == 404
        assert client.get("/v1/runs/missing").status_code == 404
