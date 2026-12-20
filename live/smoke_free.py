#!/usr/bin/env python3
"""Live free-tier smoke batch for the crewAI x VektorFlow integration.

Runs 5 representative scenarios from the 40-test offline suite against a real
provider using free-tier quota only.

This is deliberately separate from the offline suite: offline tests are
deterministic mock verification (40/40); these results are labelled
live-verified and must never be merged into the mock count.

Supported providers:
  gemini      Google Gemini API via crewAI's native google-genai provider.
              Free-tier AI Studio key (GEMINI_API_KEY or --key-file).
  openrouter  OpenRouter `:free` model via the OpenAI-compatible route
              (OPENROUTER_API_KEY). Use a model id ending in `:free`.
  meta        PAID, opt-in only: Meta Model API (OpenAI-compatible Chat
              Completions, https://api.meta.ai/v1, model muse-spark-1.3,
              MODEL_API_KEY). Pay-as-you-go; disabled unless BOTH
              --allow-paid-meta and --max-cost-usd are passed, and no paid
              fallback exists for any other provider. Use only with explicit
              approval for Meta Model API spend.

Usage:
    GEMINI_API_KEY=... python live/smoke_free.py --provider gemini \
        [--model gemini/gemini-3.5-flash-lite] [--out FILE]
    OPENROUTER_API_KEY=... python live/smoke_free.py --provider openrouter \
        [--model z-ai/glm-5.3:free] [--out FILE]
    MODEL_API_KEY=... python live/smoke_free.py --provider meta \
        --allow-paid-meta --max-cost-usd 0.25 \
        [--model muse-spark-1.3] [--suite extended] [--out FILE]
"""

# Extended live suite (--suite extended) adds:
#   6_flow_start_listen, 7_guardrail_retry_then_pass,
#   8_adapter_two_step_flow (the VektorFlow adapter running live).

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from typing import Any, Callable

# Telemetry off before importing crewai.
for _k in ("OTEL_SDK_DISABLED", "CREWAI_DISABLE_TELEMETRY",
           "CREWAI_DISABLE_TRACKING", "CREWAI_DISABLE_VERSION_CHECK"):
    os.environ.setdefault(_k, "true")
os.environ.setdefault("CREWAI_TESTING", "true")

DEFAULTS = {
    "gemini": "gemini/gemini-3.5-flash-lite",
    "openrouter": "z-ai/glm-5.3:free",
    "meta": "muse-spark-1.3",
}
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
META_BASE_URL = "https://api.meta.ai/v1"
META_MAX_TOKENS = 1024
# Published Standard-mode pay-as-you-go rates (USD per 1M tokens) from
# https://dev.meta.ai/docs/pricing-rate-limits, checked 2026-12-20.
META_PRICING_PER_MILLION_USD = {
    "muse-spark-1.3": {"input": 1.25, "cached_input": 0.15, "output": 4.25},
    "muse-spark-1.2": {"input": 1.25, "cached_input": 0.15, "output": 4.25},
    "muse-spark-1.1": {"input": 1.25, "cached_input": 0.15, "output": 4.25},
}


def estimate_meta_cost(usage: dict[str, Any] | None, model: str) -> float | None:
    """Estimate USD cost from crewAI's token usage summary and published rates.

    Conservative: prompt tokens minus any reported cached tokens are billed at
    the input rate, cached tokens at the cached-input rate. Reasoning tokens
    are assumed to be included in completion_tokens (as documented for Meta
    Model API) and if a separate reasoning count is larger, the larger count is
    used for output. This is an estimate, not a provider billing invoice.
    """
    pricing = META_PRICING_PER_MILLION_USD.get(model)
    if not usage or pricing is None:
        return None
    prompt = int(usage.get("prompt_tokens") or 0)
    cached = min(int(usage.get("cached_prompt_tokens") or 0), max(prompt, 0))
    uncached = max(prompt - cached, 0)
    completion = int(usage.get("completion_tokens") or 0)
    reasoning = int(usage.get("reasoning_tokens") or 0)
    output = max(completion, reasoning)
    cost = (
        uncached * pricing["input"]
        + cached * pricing["cached_input"]
        + output * pricing["output"]
    ) / 1_000_000
    return round(cost, 6)
SCENARIO_TIMEOUT = 180
RETRYABLE_MARKERS = (
    "429", "resource_exhausted", "quota", "rate limit", "rate_limit",
    "timed out", "timeout", "deadline exceeded", "503",
    "service unavailable", "500", "connection reset", "remotely closed",
    "temporarily unavailable", "overloaded",
)


class _Timeout(Exception):
    pass


def _alarm(signum: int, frame: Any) -> None:
    raise _Timeout(f"scenario exceeded {SCENARIO_TIMEOUT}s")


def _retryable(exc: BaseException) -> bool:
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in msg for marker in RETRYABLE_MARKERS)


def run_scenario(
    name: str,
    fn: Callable[[], tuple[bool, str, dict[str, Any]]],
    retries: int = 2,
) -> dict[str, Any]:
    start = time.time()
    attempts = 0
    retry_wait_s = 0.0
    ok = False
    detail = ""
    extra: dict[str, Any] = {}
    while True:
        attempts += 1
        signal.signal(signal.SIGALRM, _alarm)
        signal.alarm(SCENARIO_TIMEOUT)
        try:
            ok, detail, extra = fn()
            signal.alarm(0)
            break
        except _Timeout as e:
            signal.alarm(0)
            ok, detail, extra = False, str(e), {}
        except Exception as e:  # noqa: BLE001 - smoke harness records everything
            signal.alarm(0)
            ok, detail, extra = False, f"{type(e).__name__}: {str(e)[:300]}", {}
        if attempts > retries or not _retryable(Exception(detail)):
            break
        wait = 5.0 * attempts
        retry_wait_s += wait
        print(f"  retryable failure in {name} (attempt {attempts}): "
              f"{detail[:120]} -> waiting {wait}s", file=sys.stderr)
        time.sleep(wait)
    return {
        "scenario": name,
        "passed": bool(ok),
        "detail": detail,
        "latency_s": round(time.time() - start - retry_wait_s, 2),
        "attempts": attempts,
        "retry_wait_s": round(retry_wait_s, 2),
        **extra,
    }


def check_openrouter_cost(api_key: str, model: str, timeout: float = 60.0) -> dict[str, Any]:
    """Preflight one tiny :free request and read usage.cost from OpenRouter.

    The key is sent only in the Authorization header and never returned or
    written to results. A non-zero reported cost aborts the smoke run.
    """
    import httpx

    attempts = 0
    last_error = ""
    while attempts < 3:
        attempts += 1
        try:
            response = httpx.post(
                f"{OPENROUTER_BASE_URL}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply OK"}],
                    "max_tokens": 2,
                    "usage": {"include": True},
                },
                timeout=timeout,
            )
            if response.status_code == 429:
                last_error = f"HTTP 429: {response.text[:200]}"
                if attempts < 3:
                    time.sleep(10 * attempts)
                    continue
                return {"checked": False, "error": last_error, "attempts": attempts}
            response.raise_for_status()
            data = response.json()
            usage = data.get("usage") or {}
            cost = usage.get("cost")
            return {
                "checked": True,
                "http_status": response.status_code,
                "model": model,
                "reported_cost_usd": cost,
                "verified_zero_cost": cost == 0,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "attempts": attempts,
            }
        except Exception as exc:  # noqa: BLE001 - recorded in results
            last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            if attempts < 3:
                time.sleep(5 * attempts)
    return {"checked": False, "error": last_error, "attempts": attempts}


def make_llm(provider: str, api_key: str, model: str):
    from crewai import LLM

    if provider == "gemini":
        return LLM(
            model=model,
            api_key=api_key,
            temperature=0,
            timeout=120,
            max_retries=1,
        )
    if provider == "openrouter":
        if not model.endswith(":free"):
            raise SystemExit("openrouter smoke only allows :free models")
        return LLM(
            model=model,
            custom_openai=True,
            base_url=OPENROUTER_BASE_URL,
            api_key=api_key,
            temperature=0,
            timeout=120,
            max_retries=1,
        )
    if provider == "meta":
        if model not in META_PRICING_PER_MILLION_USD:
            raise SystemExit(
                "meta provider rejects unknown-cost models; allowed: "
                + ", ".join(sorted(META_PRICING_PER_MILLION_USD))
            )
        return LLM(
            model=model,
            custom_openai=True,
            base_url=META_BASE_URL,
            api_key=api_key,
            temperature=0,
            timeout=120,
            max_retries=1,
            max_tokens=META_MAX_TOKENS,
        )
    raise SystemExit(f"unknown provider: {provider}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=sorted(DEFAULTS),
                    default=os.environ.get("SMOKE_PROVIDER", "gemini"))
    ap.add_argument("--model", default=None,
                    help="defaults per provider; see module docstring")
    ap.add_argument("--key-file", default=None,
                    help="read the provider API key from this file")
    ap.add_argument("--out", default=None)
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--pause", type=float, default=2.0,
                    help="seconds to pause between scenarios")
    ap.add_argument("--suite", choices=["basic", "extended"], default="basic",
                    help="basic = 5 scenarios; extended adds flow, guardrail "
                         "retry and VektorFlow adapter flow")
    ap.add_argument("--allow-paid-meta", action="store_true",
                    help="PAID opt-in for --provider meta only: explicitly "
                         "authorize pay-as-you-go Meta Model API requests")
    ap.add_argument("--max-cost-usd", type=float, default=0.25,
                    help="cost cap for paid meta runs (default 0.25); "
                         "run aborts between scenarios when estimated cost "
                         "reaches the cap")
    args = ap.parse_args()

    model = args.model or os.environ.get("SMOKE_MODEL") or DEFAULTS[args.provider]
    if args.provider == "meta":
        if not args.allow_paid_meta:
            print(
                "ERROR: meta provider is PAID (pay-as-you-go, no free tier). "
                "Free-only default blocks it; pass --allow-paid-meta only with "
                "explicit approval for Meta Model API spend.",
                file=sys.stderr,
            )
            return 2
        if args.max_cost_usd <= 0:
            print("ERROR: --max-cost-usd must be positive", file=sys.stderr)
            return 2
        if model not in META_PRICING_PER_MILLION_USD:
            print(
                "ERROR: meta provider rejects unknown-cost model "
                f"{model!r}; allowed: "
                + ", ".join(sorted(META_PRICING_PER_MILLION_USD)),
                file=sys.stderr,
            )
            return 2
    env_name = {
        "gemini": "GEMINI_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
        "meta": "MODEL_API_KEY",
    }[args.provider]
    key = os.environ.get(env_name, "").strip()
    if not key and args.key_file:
        with open(args.key_file) as f:
            key = f.read().strip()
    if not key:
        print(f"{env_name} not set (or use --key-file)", file=sys.stderr)
        return 2

    from crewai import Agent, Crew, Task
    from crewai.tools import tool
    from pydantic import BaseModel, Field

    llm = make_llm(args.provider, key, model)
    tool_calls: list[str] = []

    provider_cost_check = None
    if args.provider == "openrouter":
        provider_cost_check = check_openrouter_cost(key, model)
        print("openrouter cost check:", json.dumps(provider_cost_check), flush=True)
        if (
            provider_cost_check.get("checked")
            and provider_cost_check.get("reported_cost_usd") not in (0, 0.0)
        ):
            print(
                "ERROR: OpenRouter reported non-zero cost for a :free model; "
                "aborting without further requests",
                file=sys.stderr,
            )
            return 3

    @tool("add_numbers")
    def add_numbers(a: int, b: int) -> str:
        """Add two integers and return the sum as a string."""
        tool_calls.append(f"{a}+{b}")
        return str(a + b)

    class WeatherReport(BaseModel):
        city: str = Field(description="city name")
        temp_c: int = Field(description="temperature in Celsius")

    def s1_raw_llm():
        out = llm.call("Reply with exactly one word: PONG")
        text = str(out)
        return ("PONG" in text.upper(), f"reply={text[:80]!r}", {})

    def s2_single_agent():
        a = Agent(role="MathAssistant", goal="Answer arithmetic accurately",
                  backstory="You answer with just the number.", llm=llm, max_iter=2)
        t = Task(description="What is 19 + 23? Answer with only the number.",
                 expected_output="an integer", agent=a)
        out = Crew(agents=[a], tasks=[t]).kickoff()
        raw = str(out.raw)
        ok = "42" in raw
        return (ok, f"raw={raw[:120]!r}", {})

    def s3_tool_call():
        tool_calls.clear()
        a = Agent(role="Calculator", goal="Use the add_numbers tool for arithmetic",
                  backstory="Never compute in your head; always call add_numbers.",
                  llm=llm, tools=[add_numbers], max_iter=4)
        t = Task(description="Call the add_numbers tool with a=17 and b=25, then report the result.",
                 expected_output="the number 42", agent=a)
        out = Crew(agents=[a], tasks=[t]).kickoff()
        raw = str(out.raw)
        invoked = list(tool_calls) == ["17+25"]
        ok = invoked and "42" in raw
        return (ok, f"tool_invoked={tool_calls} raw={raw[:120]!r}", {})

    def s4_structured_output():
        a = Agent(role="WeatherExtractor", goal="Extract structured weather facts",
                  backstory="You return clean structured data.", llm=llm, max_iter=2)
        t = Task(description="The weather in Paris is 21 degrees Celsius. Return the city and temperature.",
                 expected_output="WeatherReport", agent=a, output_pydantic=WeatherReport)
        out = Crew(agents=[a], tasks=[t]).kickoff()
        p = out.pydantic
        ok = isinstance(p, WeatherReport) and p.city.lower() == "paris" and p.temp_c == 21
        return (ok, f"pydantic={p.model_dump() if p else None}", {})

    def s5_two_agent_crew():
        researcher = Agent(role="Researcher", goal="List facts",
                          backstory="You give short factual answers.", llm=llm, max_iter=2)
        writer = Agent(role="Writer", goal="Write a one-line summary",
                       backstory="You write concise summaries.", llm=llm, max_iter=2)
        t1 = Task(description="Name the capital of France.", expected_output="capital name",
                  agent=researcher)
        t2 = Task(description="Write one short sentence stating the capital of France.",
                  expected_output="one sentence", agent=writer, context=[t1])
        out = Crew(agents=[researcher, writer], tasks=[t1, t2]).kickoff()
        raw = str(out.raw)
        ok = "paris" in raw.lower() and t1.output is not None and t2.output is not None
        return (ok, f"t1={str(t1.output.raw)[:60]!r} final={raw[:100]!r}", {})

    def s6_flow_start_listen():
        from crewai.flow import Flow, listen, start

        class LiveFlow(Flow):
            _skip_auto_memory = True

            @start()
            def first(self):
                self.state["answer"] = str(
                    llm.call("Reply with exactly one word: FLOW")
                )

            @listen(first)
            def second(self):
                return self.state.get("answer")

        flow = LiveFlow()
        result = flow.kickoff()
        text = str(result)
        ok = "FLOW" in text.upper()
        return ok, f"result={text[:80]!r}", {}

    def s7_guardrail_retry_then_pass():
        attempts: list[int] = []

        def guard(output):
            attempts.append(1)
            if len(attempts) == 1:
                return False, "first attempt rejected to exercise retry"
            return True, output

        a = Agent(role="GuardedAssistant", goal="Follow the format exactly",
                  backstory="You answer exactly as asked.",
                  llm=llm, max_iter=2)
        t = Task(
            description="Reply with exactly one word: GUARDED",
            expected_output="one word",
            agent=a,
            guardrail=guard,
            guardrail_max_retries=1,
        )
        out = Crew(agents=[a], tasks=[t]).kickoff()
        raw = str(out.raw)
        ok = len(attempts) >= 2 and "GUARDED" in raw.upper()
        return (ok, f"guardrail_calls={len(attempts)} raw={raw[:120]!r}",
                {"guardrail_calls": len(attempts)})

    def s8_adapter_two_step_flow():
        import tempfile
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from vektorflow_crewai import LocalRunStore, VektorFlowAdapter, WorkflowSpec

        spec = WorkflowSpec(
            name="live-adapter-flow",
            version="1.0.0",
            agents=[
                {
                    "id": "writer",
                    "role": "Concise Writer",
                    "goal": "Follow short instructions exactly",
                    "backstory": "You write one short response.",
                    "llm": "default",
                    "max_iter": 2,
                }
            ],
            steps=[
                {
                    "id": "first",
                    "agent": "writer",
                    "description": "Reply with exactly one word: ADAPTER",
                    "expected_output": "one word",
                },
                {
                    "id": "second",
                    "agent": "writer",
                    "depends_on": ["first"],
                    "description": (
                        "Write one short sentence that includes the word "
                        "ADAPTER and repeats the previous step output."
                    ),
                    "expected_output": "one sentence",
                },
            ],
        )
        with tempfile.TemporaryDirectory(prefix="vf-live-") as tmp:
            adapter = VektorFlowAdapter(
                spec,
                llms={"default": llm},
                store=LocalRunStore(os.path.join(tmp, "runs")),
            )
            record = adapter.run({})
        statuses = {step["id"]: step["status"] for step in record.steps}
        second = str(record.outputs.get("second", ""))
        ok = (
            record.status == "succeeded"
            and statuses == {"first": "succeeded", "second": "succeeded"}
            and "ADAPTER" in second.upper()
        )
        return (
            ok,
            f"status={record.status} statuses={statuses} "
            f"final={second[:100]!r}",
            {"steps": statuses},
        )

    scenarios = [
        ("1_raw_llm_call", s1_raw_llm),
        ("2_single_agent_task", s2_single_agent),
        ("3_tool_call", s3_tool_call),
        ("4_structured_output", s4_structured_output),
        ("5_two_agent_crew", s5_two_agent_crew),
    ]
    if args.suite == "extended":
        scenarios += [
            ("6_flow_start_listen", s6_flow_start_listen),
            ("7_guardrail_retry_then_pass", s7_guardrail_retry_then_pass),
            ("8_adapter_two_step_flow", s8_adapter_two_step_flow),
        ]

    results = []
    aborted_reason = None
    for idx, (name, fn) in enumerate(scenarios):
        if args.provider == "meta":
            try:
                so_far = estimate_meta_cost(
                    llm.get_token_usage_summary().model_dump(), model
                )
            except Exception:
                so_far = None
            if so_far is not None and so_far >= args.max_cost_usd:
                aborted_reason = "cost_cap_reached"
                print(
                    f"ERROR: estimated Meta cost ${so_far:.6f} reached cap "
                    f"${args.max_cost_usd:.6f}; stopping before {name}",
                    file=sys.stderr,
                )
                break
        if idx and args.pause > 0:
            time.sleep(args.pause)
        results.append(run_scenario(name, fn, retries=args.retries))
        r = results[-1]
        print(f"[{'PASS' if r['passed'] else 'FAIL'}] {r['scenario']} "
              f"({r['latency_s']}s, attempts={r['attempts']}) {r['detail'][:160]}",
              flush=True)

    passed = sum(r["passed"] for r in results)
    try:
        usage = llm.get_token_usage_summary().model_dump()
    except Exception:  # never fail the report because usage isn't available
        usage = None
    estimated_cost_usd = None
    if args.provider == "meta":
        estimated_cost_usd = estimate_meta_cost(usage, model)
        cost_usd = estimated_cost_usd
        billing_note = (
            "PAID provider: Meta Model API is pay-as-you-go (no free tier); "
            "run was explicitly authorized with --allow-paid-meta. Cost is an "
            "estimate from published Standard-mode token rates "
            f"(input ${META_PRICING_PER_MILLION_USD[model]['input']}/1M, "
            f"cached input ${META_PRICING_PER_MILLION_USD[model]['cached_input']}/1M, "
            f"output ${META_PRICING_PER_MILLION_USD[model]['output']}/1M) and "
            "reported token usage; it is not a provider billing invoice."
        )
    elif provider_cost_check and provider_cost_check.get("verified_zero_cost"):
        cost_usd = provider_cost_check.get("reported_cost_usd")
        billing_note = (
            "OpenRouter preflight response reported usage.cost = 0 for the "
            ":free model; all requests used only this :free model and no "
            "paid fallback was configured."
        )
    elif provider_cost_check and provider_cost_check.get("checked"):
        cost_usd = provider_cost_check.get("reported_cost_usd")
        billing_note = (
            "OpenRouter preflight did not report cost = 0; model id ends in "
            ":free and no paid fallback was configured, but zero cost is not "
            "independently verified."
        )
    elif provider_cost_check:
        cost_usd = None
        billing_note = (
            "OpenRouter cost preflight could not complete (see "
            "provider_cost_check); model id ends in :free and no paid "
            "fallback was configured, but zero cost is not independently "
            "verified."
        )
    else:
        cost_usd = None
        billing_note = ("Provider API does not report billing/cost in these "
                        "responses; no paid fallback or alternate model was used.")
    is_meta = args.provider == "meta"
    record = {
        "kind": "live-paid-meta-smoke" if is_meta else "live-free-tier-smoke",
        "verification": "live-verified",
        "suite": args.suite,
        "free_tier": not is_meta,
        "note": ("Live smoke is separate from the 40-test offline mock suite; "
                 "do not add these counts to the mock 40/40."),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": args.provider,
        "model": model,
        "api_key_source": (
            "user-supplied MODEL_API_KEY for explicitly authorized paid Meta "
            "verification (value not recorded)"
            if is_meta
            else "user-supplied free-tier key (value not recorded)"
        ),
        "cost_usd": cost_usd,
        "estimated_cost_usd": estimated_cost_usd,
        "cost_basis": (
            "estimated_from_published_rates_and_reported_usage"
            if is_meta
            else ("provider_reported_zero_cost" if cost_usd == 0 else None)
        ),
        "cost_cap_usd": args.max_cost_usd if is_meta else None,
        "pricing_usd_per_million_tokens": (
            META_PRICING_PER_MILLION_USD.get(model) if is_meta else None
        ),
        "paid_provider_authorized": is_meta,
        "aborted_reason": aborted_reason,
        "scenarios_planned": len(scenarios),
        "provider_cost_check": provider_cost_check,
        "billing_note": billing_note,
        "scenarios_passed": passed,
        "scenarios_total": len(results),
        "total_latency_s": round(sum(r["latency_s"] + r["retry_wait_s"] for r in results), 2),
        "token_usage": usage,
        "results": results,
    }
    out_path = args.out or os.path.join(
        os.path.dirname(__file__), "results",
        f"live-smoke-{args.provider}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(record, f, indent=2)
        f.write("\n")
    print(f"live smoke: {passed}/{len(results)} passed in {record['total_latency_s']}s "
          f"provider={args.provider} model={model}")
    if usage:
        print("token_usage:", json.dumps(usage))
    if is_meta:
        print(f"meta estimated_cost_usd: {estimated_cost_usd} "
              f"(cap ${args.max_cost_usd:.6f}; estimate from published rates)")
    print("saved:", out_path)
    if aborted_reason:
        return 4
    return 0 if passed == len(results) and len(results) == len(scenarios) else 1


if __name__ == "__main__":
    raise SystemExit(main())
