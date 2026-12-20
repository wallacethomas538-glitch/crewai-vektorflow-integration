"""Extension tests for capabilities unavailable on the minimal musl host.

These tests run in the GitHub Actions x86_64 Linux "extras" job where
lancedb/cel-python/mcp are installable, and in any environment that has those
free OSS extras installed. They are separate from the 40-test offline suite.
"""

from __future__ import annotations

from pathlib import Path
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

import mock_backends
from crewai import Agent, Crew, Task
from crewai.flow import Flow
from crewai.mcp.config import MCPServerHTTP, MCPServerStdio

MOCK_SERVER_SCRIPT = '''\
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("vektor-test")

@mcp.tool()
def check_stock(sku: str) -> str:
    """Return stock availability for a SKU."""
    return f"STOCK[{sku}]=7"

if __name__ == "__main__":
    mcp.run(transport="stdio")
'''


def _requires(module: str):
    return pytest.importorskip(module, reason=f"{module} not installed")


# --------------------------------------------------------------------------
# CEL / declarative FlowDefinition
# --------------------------------------------------------------------------


def test_41_cel_declarative_flow_expression_and_each_if():
    _requires("celpy")

    class _Flow(Flow):
        _skip_auto_memory = True

    declaration = {
        "schema": "crewai.flow/v1",
        "name": "CelSkuFlow",
        "methods": {
            "seed": {
                "start": True,
                "do": {"call": "expression", "expr": "'seed-ok'"},
            },
            "process_rows": {
                "listen": "seed",
                "do": {
                    "call": "each",
                    "in": "state.rows",
                    "do": [
                        {
                            "name": "kind",
                            "action": {
                                "call": "expression",
                                "expr": "item.kind",
                            },
                        },
                        {
                            "name": "kept",
                            "if": "outputs.kind == 'keep' && item.qty > 0",
                            "action": {
                                "call": "expression",
                                "expr": "'kept:' + item.sku",
                            },
                        },
                        {
                            "name": "skipped",
                            "if": "outputs.kind != 'keep'",
                            "action": {
                                "call": "expression",
                                "expr": "'skipped:' + item.sku",
                            },
                        },
                    ],
                },
            },
        },
    }
    flow = _Flow.from_declaration(contents=declaration)
    result = flow.kickoff(
        inputs={
            "rows": [
                {"kind": "keep", "sku": "A", "qty": 2},
                {"kind": "drop", "sku": "B", "qty": 0},
            ]
        }
    )
    assert result == ["kept:A", "skipped:B"]
    assert flow._method_outputs[0]["method"] == "seed"


def test_42_cel_invalid_expression_rejected_at_load():
    _requires("celpy")
    declaration = {
        "schema": "crewai.flow/v1",
        "name": "BadCelFlow",
        "methods": {
            "begin": {
                "start": True,
                "do": {"call": "expression", "expr": "'ok'"},
            },
            "next": {
                "listen": "begin",
                "do": {
                    "call": "each",
                    "in": "state.rows",
                    "do": [
                        {
                            "name": "bad",
                            "if": "outputs.unknown_root == ",
                            "action": {
                                "call": "expression",
                                "expr": "item",
                            },
                        }
                    ],
                },
            },
        },
    }
    with pytest.raises((ValidationError, ValueError)):
        Flow.from_declaration(contents=declaration)


# --------------------------------------------------------------------------
# Streaming / guardrail failure / rate-limit backoff
# --------------------------------------------------------------------------


def test_43_streaming_crew_yields_chunks(opencode_llm):
    agent = Agent(role="Streamer", goal="Stream", backstory="b", llm=opencode_llm)
    task = Task(description="stream this answer", expected_output="text", agent=agent)
    streaming = Crew(agents=[agent], tasks=[task], stream=True, verbose=False).kickoff()
    chunks = [chunk.content for chunk in streaming]
    assert len(chunks) >= 2
    assert "opencode" in "".join(chunks)
    assert "opencode" in streaming.result.raw


def test_44_guardrail_exhaustion_raises(muse_llm):
    calls: list[int] = []

    def always_fail(output):
        calls.append(1)
        return False, "always fails"

    agent = Agent(role="Guarded", goal="Fail", backstory="b", llm=muse_llm)
    task = Task(
        description="produce output",
        expected_output="good",
        agent=agent,
        guardrail=always_fail,
        guardrail_max_retries=1,
    )
    with pytest.raises(Exception, match="guardrail validation after 1 retries"):
        Crew(agents=[agent], tasks=[task]).kickoff()
    assert len(calls) >= 2


def test_45_rate_limit_429_retries_and_backoff(opencode_llm):
    from crewai import LLM

    # max_retries=0 disables SDK retries so crewAI's BaseLLM rate-limit retry
    # policy is the only retry layer.
    limited = LLM(
        model="opencode-clone",
        custom_openai=True,
        base_url=f"{opencode_llm.base_url}",
        api_key="sk-mock-not-a-real-key",
        temperature=0.0,
        max_retries=0,
    )
    mock_backends.STATE.rate_limit_next["opencode"] = 1
    mock_backends.STATE.retry_after["opencode"] = "0.2"
    out = limited.call("retry after 429")
    assert "opencode" in out
    st = mock_backends.STATE.stat("opencode")
    assert st.calls == 2
    assert st.errors == 1
    timestamps = [
        r["ts"] for r in mock_backends.STATE.requests if r["backend"] == "opencode"
    ]
    assert len(timestamps) == 2
    assert timestamps[1] - timestamps[0] >= 0.5


def test_46_rate_limit_helper_honors_retry_after_header():
    from crewai.llms.retry import run_with_rate_limit_retry

    class _RateLimited(Exception):
        status_code = 429
        headers = {"Retry-After": "1.5"}

    attempts: list[int] = []
    sleeps: list[float] = []

    def operation():
        attempts.append(1)
        if len(attempts) == 1:
            raise _RateLimited("rate limit exceeded")
        return "recovered"

    result = run_with_rate_limit_retry(operation, sleep=sleeps.append)
    assert result == "recovered"
    assert len(attempts) == 2
    assert sleeps == [1.5]


def test_47_rate_limit_helper_does_not_retry_non_throttle_errors():
    from crewai.llms.retry import run_with_rate_limit_retry

    attempts: list[int] = []
    sleeps: list[float] = []

    def operation():
        attempts.append(1)
        raise ValueError("invalid request")

    with pytest.raises(ValueError, match="invalid request"):
        run_with_rate_limit_retry(operation, sleep=sleeps.append)
    assert len(attempts) == 1
    assert sleeps == []


def test_48_rate_limit_helper_gives_up_after_three_attempts():
    from crewai.llms.retry import run_with_rate_limit_retry

    class _AlwaysLimited(Exception):
        status_code = 429

    attempts: list[int] = []
    sleeps: list[float] = []

    def operation():
        attempts.append(1)
        raise _AlwaysLimited("too many requests")

    with pytest.raises(_AlwaysLimited):
        run_with_rate_limit_retry(operation, sleep=sleeps.append)
    assert len(attempts) == 3
    assert len(sleeps) == 2


# --------------------------------------------------------------------------
# MCP integration (real stdio server + HTTP config resolution)
# --------------------------------------------------------------------------


def test_49_mcp_stdio_discovery_and_tool_call(tmp_path: Path, opencode_llm):
    _requires("mcp")
    script = tmp_path / "mcp_server.py"
    script.write_text(MOCK_SERVER_SCRIPT, encoding="utf-8")
    config = MCPServerStdio(command=sys.executable, args=[str(script)])
    agent = Agent(
        role="Stock Agent",
        goal="Check stock",
        backstory="b",
        llm=opencode_llm,
        mcps=[config],
    )
    tools = agent.get_mcp_tools([config])
    assert len(tools) == 1
    assert tools[0].name.endswith("check_stock")
    assert tools[0].description == "Return stock availability for a SKU."
    result = tools[0].run(sku="SKU-42")
    assert "STOCK[SKU-42]=7" in str(result)


def test_50_mcp_http_config_resolves_url_and_headers(opencode_llm):
    _requires("mcp")
    from crewai.mcp.tool_resolver import MCPToolResolver

    config = MCPServerHTTP(
        url="http://127.0.0.1:9999/mcp",
        headers={"Authorization": "Bearer env-test"},
    )
    agent = Agent(
        role="HTTP MCP Agent",
        goal="Use MCP",
        backstory="b",
        llm=opencode_llm,
        mcps=[config],
    )
    resolver = MCPToolResolver(agent=agent, logger=agent._logger)
    fake_client = AsyncMock()
    fake_client.connected = False
    fake_client.connect = AsyncMock()
    fake_client.disconnect = AsyncMock()
    fake_client.list_tools = AsyncMock(
        return_value=[
            {
                "name": "lookup_stock",
                "description": "Lookup stock over HTTP MCP",
                "inputSchema": {
                    "type": "object",
                    "properties": {"sku": {"type": "string"}},
                },
            }
        ]
    )
    with patch("crewai.mcp.tool_resolver.MCPClient", return_value=fake_client) as cls:
        tools = resolver.resolve([config])
    assert len(tools) == 1
    assert tools[0].name.endswith("lookup_stock")
    transport = cls.call_args.kwargs["transport"]
    assert transport.url == "http://127.0.0.1:9999/mcp"
    assert transport.headers == {"Authorization": "Bearer env-test"}


# --------------------------------------------------------------------------
# LanceDB memory + Flow auto-memory (requires lancedb, x86_64 CI extras)
# --------------------------------------------------------------------------


def _memory_embedder():
    embedder = MagicMock()
    embedder.side_effect = lambda texts: [[0.1] * 1536 for _ in texts]
    return embedder


def test_51_lancedb_memory_remember_recall_forget(tmp_path: Path):
    _requires("lancedb")
    from crewai.memory.unified_memory import Memory

    memory = Memory(
        storage=str(tmp_path / "mem"),
        llm=MagicMock(),
        embedder=_memory_embedder(),
    )
    record = memory.remember(
        "Supplier ACME confirmed shipment.",
        scope="/orders/VF-1001",
        categories=["supplier"],
        importance=0.7,
        metadata={},
    )
    assert record.scope == "/orders/VF-1001"
    matches = memory.recall(
        "supplier shipment",
        scope="/orders/VF-1001",
        limit=5,
        depth="shallow",
    )
    assert matches
    assert "ACME" in matches[0].record.content
    assert memory.forget(scope="/orders/VF-1001") >= 1
    assert memory._storage.count("/orders/VF-1001") == 0
    memory.close()


def test_52_flow_default_auto_memory_constructs_with_lancedb(tmp_path: Path):
    _requires("lancedb")
    from crewai.memory.storage.lancedb_storage import LanceDBStorage
    from crewai.memory.unified_memory import Memory

    class DefaultMemoryFlow(Flow):
        pass

    flow = DefaultMemoryFlow()
    try:
        assert isinstance(flow.memory, Memory)
        assert isinstance(flow.memory._storage, LanceDBStorage)
    finally:
        flow.memory.close()


def test_53_flow_remember_recall_with_lancedb_memory(tmp_path: Path):
    _requires("lancedb")
    from crewai.memory.unified_memory import Memory

    memory = Memory(
        storage=str(tmp_path / "flow_mem"),
        llm=MagicMock(),
        embedder=_memory_embedder(),
    )

    class FlowWithMemory(Flow):
        pass

    flow = FlowWithMemory()
    flow.memory = memory
    try:
        flow.remember(
            "Flow persisted a triage decision.",
            scope="/flow",
            categories=[],
            importance=0.6,
            metadata={},
        )
        results = flow.recall("triage decision", limit=5, depth="shallow")
        assert results
        assert "triage decision" in results[0].record.content
    finally:
        memory.close()
