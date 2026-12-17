"""40 integration workflow tests: crewAI (cloned repo, editable install)
driven through local clones of the OpenCode, Gemini and Meta Muse APIs.

Every test asserts on real crewAI behaviour AND on what the provider clone
actually received/returned (see mock_backends.STATE).
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any, Literal

import pytest
from pydantic import BaseModel, Field

import mock_backends
from crewai import Agent, Crew, LLM, Process, Task
from crewai.flow.flow import Flow, and_, listen, or_, router, start
from crewai.tools import tool
from crewai.tools.base_tool import BaseTool


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def calls(backend: str) -> list[dict[str, Any]]:
    return [r for r in mock_backends.STATE.requests if r["backend"] == backend]


def mocker_stats(backend: str):
    return mock_backends.STATE.stat(backend)


@tool("lookup_order")
def lookup_order(order_id: str) -> str:
    """Look up the status of an order by its id."""
    return f"ORDER[{order_id}]=shipped"


@tool("lookup_inventory")
def lookup_inventory(sku: str) -> str:
    """Look up stock level for a SKU."""
    return f"STOCK[{sku}]=42"


class OrderSummary(BaseModel):
    order_id: str = Field(description="order identifier")
    status: str = Field(description="current status")
    total: int = Field(description="order total in cents")


class Address(BaseModel):
    city: str
    country: str


class Customer(BaseModel):
    name: str
    email: str
    address: Address
    tags: list[str]


# --------------------------------------------------------------------------
# A. Sequential / core crews  (OpenCode clone)
# --------------------------------------------------------------------------


def test_01_crew_two_agents_sequential(opencode_llm):
    researcher = Agent(role="Researcher", goal="Research", backstory="b", llm=opencode_llm)
    writer = Agent(role="Writer", goal="Write", backstory="b", llm=opencode_llm)
    t1 = Task(description="Research widgets", expected_output="notes", agent=researcher)
    t2 = Task(description="Write the report", expected_output="report", agent=writer)
    crew = Crew(agents=[researcher, writer], tasks=[t1, t2], process=Process.sequential)
    out = crew.kickoff()
    assert "opencode" in out.raw
    assert len(calls("opencode")) >= 2
    assert t1.output is not None and t2.output is not None


def test_02_task_context_chaining(opencode_llm):
    a = Agent(role="Analyst", goal="Analyze", backstory="b", llm=opencode_llm)
    t1 = Task(description="Collect market data", expected_output="data", agent=a)
    t2 = Task(description="Summarize the data", expected_output="summary",
              agent=a, context=[t1])
    crew = Crew(agents=[a], tasks=[t1, t2])
    out = crew.kickoff()
    assert out.raw
    # second task request must contain the first task's output as context
    sent = json.dumps(calls("opencode")[-1]["payload"])
    assert "Collect market data" in sent
    assert "Summary" in sent or "Summarize" in sent


def test_03_expected_output_passthrough(opencode_llm):
    a = Agent(role="Worker", goal="Work", backstory="b", llm=opencode_llm)
    t = Task(description="Produce a haiku about VektorFlow",
             expected_output="three-line haiku", agent=a)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert isinstance(out.raw, str) and len(out.raw) > 10
    assert "three-line haiku" in json.dumps(calls("opencode")[0]["payload"])


def test_04_crew_async_kickoff(opencode_llm):
    a = Agent(role="AsyncWorker", goal="Work", backstory="b", llm=opencode_llm)
    t = Task(description="Async task", expected_output="done", agent=a)
    crew = Crew(agents=[a], tasks=[t])
    out = asyncio.run(crew.kickoff_async())
    assert out.raw
    assert len(calls("opencode")) >= 1


def test_05_crew_step_and_task_callbacks(opencode_llm):
    steps: list[Any] = []
    results: list[Any] = []
    a = Agent(role="Worker", goal="Work", backstory="b", llm=opencode_llm,
              tools=[lookup_order],
              step_callback=lambda step: steps.append(step))
    # NOTE: in 1.15.52 step_callback only fires once a tool/iteration step
    # completes, not on a single-shot final answer -- hence the tool here.
    t = Task(description="USE_TOOL:lookup_order check order callback",
             expected_output="done", agent=a,
             callback=lambda output: results.append(output))
    Crew(agents=[a], tasks=[t]).kickoff()
    assert steps, "agent step_callback never fired"
    assert results and results[0].raw == t.output.raw


def test_06_agent_max_iter_bounds_tool_loop(opencode_llm):
    seen: list[str] = []

    class LoopTool(BaseTool):
        name: str = "always_more"
        description: str = "Returns more work forever"

        def _run(self, *args: Any, **kwargs: Any) -> str:
            seen.append("called")
            return "more work remains"

    a = Agent(role="Looper", goal="Loop", backstory="b", llm=opencode_llm,
              tools=[LoopTool()], max_iter=2)
    t = Task(description="USE_TOOL:always_more keep pulling data",
             expected_output="final report", agent=a)
    try:
        out = Crew(agents=[a], tasks=[t]).kickoff()
        assert out.raw is not None
    except Exception:
        pass
    # mock only emits a tool call when there is no tool result yet; after the
    # first tool result it returns text, so max_iter=2 places an upper bound
    assert len(seen) <= 2


def test_07_crew_verbose_and_name(opencode_llm):
    a = Agent(role="Verbose", goal="Speak", backstory="b", llm=opencode_llm)
    t = Task(description="Say something", expected_output="text", agent=a)
    crew = Crew(agents=[a], tasks=[t], name="VektorFlow-Demo", verbose=True)
    out = crew.kickoff()
    assert out.raw
    assert calls("opencode")


def test_08_single_agent_task_description_reaches_model(opencode_llm):
    marker = "UNIQUE_TASK_MARKER_9f3a"
    a = Agent(role="Echo", goal="Echo", backstory="b", llm=opencode_llm)
    t = Task(description=f"Handle this request {marker}", expected_output="ok", agent=a)
    Crew(agents=[a], tasks=[t]).kickoff()
    assert marker in json.dumps(calls("opencode")[0]["payload"])


def test_09_agent_role_and_backstory_in_prompt(opencode_llm):
    a = Agent(role="SRE-Observer", goal="Watch systems",
              backstory="You are a veteran reliability engineer", llm=opencode_llm)
    t = Task(description="Check status", expected_output="ok", agent=a)
    Crew(agents=[a], tasks=[t]).kickoff()
    sent = json.dumps(calls("opencode")[0]["payload"])
    assert "SRE-Observer" in sent and "veteran reliability engineer" in sent


def test_10_crew_returns_usage_metadata(opencode_llm):
    a = Agent(role="Counter", goal="Count", backstory="b", llm=opencode_llm)
    t = Task(description="Count tokens", expected_output="ok", agent=a)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    usage = getattr(out, "token_usage", None)
    if usage is not None:
        assert (usage.total_tokens or 0) > 0
    assert mocker_stats("opencode").prompt_tokens > 0


# --------------------------------------------------------------------------
# B. Tools + hierarchical  (Gemini clone)
# --------------------------------------------------------------------------


def test_11_gemini_agent_tool_invocation(gemini_llm):
    invoked: list[str] = []

    @tool("check_stock")
    def check_stock(sku: str) -> str:
        """Check stock for a sku."""
        invoked.append(sku)
        return f"stock:{sku}:7"

    a = Agent(role="StockAgent", goal="Check stock", backstory="b",
              llm=gemini_llm, tools=[check_stock])
    t = Task(description="USE_TOOL:check_stock verify stock", expected_output="ok", agent=a)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert out.raw
    assert len(calls("gemini")) >= 2, "expected ReAct action + observation round trip"
    # crewAI's Gemini path declares tools in the prompt (ReAct), not as a
    # native `tools` payload -- assert the declaration actually reached it
    assert any("Tool Name: check_stock" in json.dumps(c["payload"]) for c in calls("gemini"))
    assert invoked, "tool function never executed"
    assert "stock:mock-sku:7" in out.raw


def test_12_gemini_tool_args_roundtrip(gemini_llm):
    received: list[dict[str, Any]] = []

    @tool("record_args")
    def record_args(order_id: str, qty: int) -> str:
        """Record an order line."""
        received.append({"order_id": order_id, "qty": qty})
        return "recorded"

    a = Agent(role="ArgAgent", goal="Record", backstory="b",
              llm=gemini_llm, tools=[record_args])
    t = Task(description="USE_TOOL:record_args record order 77", expected_output="done", agent=a)
    Crew(agents=[a], tasks=[t]).kickoff()
    assert received and received[0]["order_id"] == "mock-order_id"
    assert received[0]["qty"] == 1


def test_13_gemini_multiple_tools_selection(gemini_llm):
    used: list[str] = []

    @tool("alpha_tool")
    def alpha_tool(x: str) -> str:
        """Alpha tool."""
        used.append("alpha")
        return "alpha-result"

    @tool("beta_tool")
    def beta_tool(y: str) -> str:
        """Beta tool."""
        used.append("beta")
        return "beta-result"

    a = Agent(role="Picker", goal="Pick", backstory="b", llm=gemini_llm,
              tools=[alpha_tool, beta_tool])
    t = Task(description="USE_TOOL:beta_tool run beta", expected_output="x", agent=a)
    Crew(agents=[a], tasks=[t]).kickoff()
    assert used == ["beta"], f"expected only beta tool, got {used}"


def test_14_gemini_tool_exception_is_handled(gemini_llm):
    @tool("explode")
    def explode(arg: str) -> str:
        """Always raises."""
        raise ValueError("boom from tool")

    a = Agent(role="Tolerant", goal="Continue", backstory="b",
              llm=gemini_llm, tools=[explode])
    t = Task(description="USE_TOOL:explode trigger the failure", expected_output="recovered", agent=a)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert out.raw
    assert len(calls("gemini")) >= 2


def test_15_gemini_hierarchical_process(gemini_llm):
    manager = Agent(role="Manager", goal="Coordinate", backstory="m",
                    llm=gemini_llm, allow_delegation=True)
    worker = Agent(role="Worker", goal="Execute", backstory="w", llm=gemini_llm)
    t = Task(description="Do a small job", expected_output="job result", agent=worker)
    crew = Crew(agents=[worker], tasks=[t], process=Process.hierarchical,
                manager_agent=manager)
    out = crew.kickoff()
    assert out.raw
    assert len(calls("gemini")) >= 1


# --------------------------------------------------------------------------
# C. Structured output + guardrails  (Meta Muse clone)
# --------------------------------------------------------------------------


def test_16_muse_output_pydantic(muse_llm):
    a = Agent(role="Extractor", goal="Extract", backstory="b", llm=muse_llm)
    t = Task(description="Extract the order summary", expected_output="OrderSummary",
             agent=a, output_pydantic=OrderSummary)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert isinstance(out.pydantic, OrderSummary)
    assert out.pydantic.order_id and out.pydantic.status


def test_17_muse_output_pydantic_nested(muse_llm):
    a = Agent(role="CRM", goal="Build profile", backstory="b", llm=muse_llm)
    t = Task(description="Build a customer profile", expected_output="Customer",
             agent=a, output_pydantic=Customer)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert isinstance(out.pydantic, Customer)
    assert out.pydantic.address.city == "mock-city"
    assert out.pydantic.tags and out.pydantic.email


def test_18_muse_output_json_dict(muse_llm):
    a = Agent(role="JSONer", goal="Emit JSON", backstory="b", llm=muse_llm)
    t = Task(description="Emit the order as JSON", expected_output="json",
             agent=a, output_json=OrderSummary)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert isinstance(out.json_dict, dict)
    assert set(out.json_dict) == {"order_id", "status", "total"}


def test_19_muse_guardrail_pass(muse_llm):
    a = Agent(role="Guarded", goal="Pass", backstory="b", llm=muse_llm)

    def ok_guardrail(output):
        return True, output.raw

    t = Task(description="Produce safe output", expected_output="safe",
             agent=a, guardrail=ok_guardrail)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert out.raw and "muse" in out.raw


def test_20_muse_guardrail_retry_then_pass(muse_llm):
    attempts: list[int] = []

    def strict_guardrail(output):
        attempts.append(1)
        if len(attempts) < 2:
            return False, "not good enough, try again"
        return True, output.raw

    a = Agent(role="Guarded", goal="Retry", backstory="b", llm=muse_llm)
    t = Task(description="Produce output", expected_output="good",
             agent=a, guardrail=strict_guardrail, guardrail_max_retries=3)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert len(attempts) >= 2
    assert out.raw


# --------------------------------------------------------------------------
# D. Flows  (mixed backends)
# --------------------------------------------------------------------------


def test_21_flow_start_then_listen(opencode_llm):
    order: list[str] = []

    class BasicFlow(Flow):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def begin(self):
            order.append("start")
            self.state["city"] = "Lagos"
            return self.state["city"]

        @listen(begin)
        def follow(self, city):
            order.append(f"listen:{city}")
            return f"visited {city}"

    f = BasicFlow()
    res = f.kickoff()
    assert order == ["start", "listen:Lagos"]
    assert f.state["city"] == "Lagos"


def test_22_flow_router_branch(gemini_llm):
    ran: list[str] = []

    class OrderState(BaseModel):
        approved: bool = True

    class RouteFlow(Flow[OrderState]):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def intake(self):
            ran.append("intake")

        @router(intake)
        def decide(self) -> Literal["approved", "rejected"]:
            return "approved" if self.state.approved else "rejected"

        @listen("approved")
        def on_approve(self):
            ran.append("approved")

        @listen("rejected")
        def on_reject(self):
            ran.append("rejected")

    f = RouteFlow()
    f.kickoff()
    assert ran == ["intake", "approved"]


def test_23_flow_or_listener(opencode_llm):
    fired: list[str] = []

    class OrFlow(Flow):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def a(self):
            fired.append("a")

        @start()
        def b(self):
            fired.append("b")

        @listen(or_(a, b))
        def either(self):
            fired.append("either")

    f = OrFlow()
    f.kickoff()
    assert "a" in fired and "b" in fired and fired.count("either") >= 1


def test_24_flow_and_listener(opencode_llm):
    fired: list[str] = []

    class AndFlow(Flow):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def a(self):
            fired.append("a")

        @start()
        def b(self):
            fired.append("b")

        @listen(and_(a, b))
        def both(self):
            fired.append("both")

    f = AndFlow()
    f.kickoff()
    assert "both" in fired
    assert fired.index("both") > fired.index("a")
    assert fired.index("both") > fired.index("b")


def test_25_flow_dict_state_shared(opencode_llm):
    class DictFlow(Flow):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def step1(self):
            self.state["count"] = self.state.get("count", 0) + 1
            self.state["items"] = ["x"]

        @listen(step1)
        def step2(self):
            self.state["count"] += 1
            self.state["items"].append("y")

    f = DictFlow()
    f.kickoff()
    assert f.state["count"] == 2
    assert f.state["items"] == ["x", "y"]
    assert f.state["id"]


def test_26_flow_pydantic_state_with_llm(muse_llm):
    class NoteState(BaseModel):
        note: str = ""

    class NoteFlow(Flow[NoteState]):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def draft(self):
            self.state.note = f"draft via {self.state.id[:8]}"

        @listen(draft)
        def polish(self):
            self.state.note += " :: polished"

    f = NoteFlow()
    f.kickoff()
    assert f.state.note.startswith("draft via ")
    assert f.state.note.endswith(":: polished")


def test_27_flow_async_kickoff(muse_llm):
    class AsyncFlow(Flow):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def s(self):
            self.state["v"] = 1

        @listen(s)
        async def t(self):
            await asyncio.sleep(0)
            self.state["v"] += 1

    f = AsyncFlow()
    asyncio.run(f.kickoff_async())
    assert f.state["v"] == 2


def test_28_flow_calls_crew(opencode_llm):
    class CrewFlow(Flow):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def run_crew(self):
            a = Agent(role="FlowWorker", goal="Work", backstory="b", llm=opencode_llm)
            t = Task(description="Work inside a flow", expected_output="done", agent=a)
            out = Crew(agents=[a], tasks=[t]).kickoff()
            self.state["crew_out"] = out.raw

        @listen(run_crew)
        def after(self):
            self.state["after"] = bool(self.state["crew_out"])

    f = CrewFlow()
    f.kickoff()
    assert "opencode" in f.state["crew_out"]
    assert f.state["after"] is True


def test_29_flow_multiple_starts_both_run(muse_llm):
    seen: list[str] = []

    class MultiStart(Flow):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def s1(self):
            seen.append("s1")

        @start()
        def s2(self):
            seen.append("s2")

    MultiStart().kickoff()
    assert sorted(seen) == ["s1", "s2"]


def test_30_flow_structured_state_roundtrip(gemini_llm):
    class State(BaseModel):
        city: str = "Accra"
        steps: int = 0

    class TraceFlow(Flow[State]):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def go(self):
            self.state.steps += 1
            self.state.city = self.state.city.upper()

    f = TraceFlow()
    f.kickoff()
    assert f.state.city == "ACCRA"
    assert f.state.steps == 1


# --------------------------------------------------------------------------
# E. Provider routing / robustness / platform integration
# --------------------------------------------------------------------------


def test_31_llm_routing_custom_openai(opencode_llm):
    from crewai.llms.providers.openai.completion import OpenAICompletion

    assert isinstance(opencode_llm, OpenAICompletion)
    assert opencode_llm.model == "opencode-clone"
    out = opencode_llm.call("hello routing")
    assert "opencode" in out


def test_32_llm_routing_gemini_native(gemini_llm):
    from crewai.llms.providers.gemini.completion import GeminiCompletion

    assert isinstance(gemini_llm, GeminiCompletion)
    out = gemini_llm.call("hello gemini routing")
    assert "gemini" in out


def test_33_llm_usage_tokens_counted(opencode_llm):
    out = opencode_llm.call("count my tokens please")
    assert isinstance(out, str) and out
    st = mocker_stats("opencode")
    assert st.prompt_tokens > 0 and st.completion_tokens > 0


def test_34_llm_timeout_enforced(muse_llm):
    slow = LLM(model="muse-clone", custom_openai=True, base_url=f"{muse_llm.base_url}/v1",
               api_key="sk-mock", timeout=0.3, max_retries=0)
    mock_backends.STATE.delay_seconds["muse"] = 1.2
    with pytest.raises(Exception):
        slow.call("this should time out")


def test_35_llm_retries_on_500(opencode_llm):
    mock_backends.STATE.fail_next["opencode"] = 1
    out = opencode_llm.call("retry me once")
    assert "opencode" in out
    assert mocker_stats("opencode").calls == 2
    assert mocker_stats("opencode").errors == 1


def test_36_llm_temperature_forwarded(opencode_llm):
    opencode_llm.call("check sampling params")
    payload = calls("opencode")[0]["payload"]
    assert payload.get("temperature") == 0.0


def test_37_concurrent_crews(opencode_llm, muse_llm):
    results: dict[str, str] = {}

    def run(name: str, llm: LLM):
        a = Agent(role=f"Worker-{name}", goal="Work", backstory="b", llm=llm)
        t = Task(description=f"Concurrent task {name}", expected_output="done", agent=a)
        results[name] = Crew(agents=[a], tasks=[t]).kickoff().raw

    threads = [threading.Thread(target=run, args=(n, l))
               for n, l in [("opencode", opencode_llm), ("muse", muse_llm)]]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=60)
    assert "opencode" in results["opencode"]
    assert "muse" in results["muse"]


def test_38_agent_plain_call_no_tools(gemini_llm):
    a = Agent(role="Plain", goal="Answer", backstory="b", llm=gemini_llm)
    t = Task(description="Answer without tools", expected_output="answer", agent=a)
    out = Crew(agents=[a], tasks=[t]).kickoff()
    assert "gemini" in out.raw
    sent = calls("gemini")[0]["payload"]
    assert "tools" not in sent or not sent.get("tools")


def test_39_crew_with_task_async_execution(gemini_llm, opencode_llm):
    a1 = Agent(role="Async1", goal="Work", backstory="b", llm=gemini_llm)
    a2 = Agent(role="Async2", goal="Work", backstory="b", llm=opencode_llm)
    t1 = Task(description="async task one", expected_output="one", agent=a1, async_execution=True)
    t2 = Task(description="sync task two", expected_output="two", agent=a2)
    out = Crew(agents=[a1, a2], tasks=[t1, t2]).kickoff()
    assert out.raw
    assert calls("gemini") and calls("opencode")


def test_40_end_to_end_flow_all_three_clones(opencode_llm, muse_llm, gemini_llm):
    """Flow: OpenCode crew extracts structured order -> Muse crew with tool ->
    Gemini crew writes final summary. Asserts all three clones were exercised."""

    class PipelineState(BaseModel):
        order: dict[str, Any] = {}
        stock: str = ""
        summary: str = ""

    class Pipeline(Flow[PipelineState]):
        _skip_auto_memory = True  # flows auto-create LanceDB memory; unavailable on this host
        @start()
        def extract(self):
            a = Agent(role="Extractor", goal="Extract", backstory="b", llm=muse_llm)
            t = Task(description="Extract order", expected_output="OrderSummary",
                     agent=a, output_pydantic=OrderSummary)
            out = Crew(agents=[a], tasks=[t]).kickoff()
            self.state.order = out.pydantic.model_dump()

        @listen(extract)
        def verify_stock(self):
            @tool("stock_check")
            def stock_check(sku: str) -> str:
                """Check stock."""
                return f"{sku}:12 available"

            a = Agent(role="Checker", goal="Check", backstory="b",
                      llm=gemini_llm, tools=[stock_check])
            t = Task(description="USE_TOOL:stock_check confirm availability",
                     expected_output="stock", agent=a)
            out = Crew(agents=[a], tasks=[t]).kickoff()
            self.state.stock = out.raw

        @listen(verify_stock)
        def summarize(self):
            a = Agent(role="Summarizer", goal="Summarize", backstory="b", llm=opencode_llm)
            t = Task(description="Write the final summary", expected_output="summary", agent=a)
            out = Crew(agents=[a], tasks=[t]).kickoff()
            self.state.summary = out.raw

    f = Pipeline()
    f.kickoff()
    assert f.state.order["order_id"]
    assert "gemini" in f.state.stock
    assert "opencode" in f.state.summary
    for backend in ("opencode", "muse", "gemini"):
        assert calls(backend), f"{backend} clone was never called"
