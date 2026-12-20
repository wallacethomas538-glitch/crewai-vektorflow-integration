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

Usage:
    GEMINI_API_KEY=... python live/smoke_free.py --provider gemini \
        [--model gemini/gemini-3.5-flash-lite] [--out FILE]
    OPENROUTER_API_KEY=... python live/smoke_free.py --provider openrouter \
        [--model google/gemma-4-31b-it:free] [--out FILE]
"""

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
    "openrouter": "google/gemma-4-31b-it:free",
}
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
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
    args = ap.parse_args()

    model = args.model or os.environ.get("SMOKE_MODEL") or DEFAULTS[args.provider]
    env_name = "GEMINI_API_KEY" if args.provider == "gemini" else "OPENROUTER_API_KEY"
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

    scenarios = [
        ("1_raw_llm_call", s1_raw_llm),
        ("2_single_agent_task", s2_single_agent),
        ("3_tool_call", s3_tool_call),
        ("4_structured_output", s4_structured_output),
        ("5_two_agent_crew", s5_two_agent_crew),
    ]

    results = []
    for idx, (name, fn) in enumerate(scenarios):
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
    record = {
        "kind": "live-free-tier-smoke",
        "verification": "live-verified",
        "note": ("Live smoke is separate from the 40-test offline mock suite; "
                 "do not add these counts to the mock 40/40."),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": args.provider,
        "model": model,
        "api_key_source": "user-supplied free-tier key (value not recorded)",
        "cost_usd": None,
        "billing_note": ("Provider API does not report billing/cost in these "
                         "responses; no paid fallback or alternate model was used."),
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
    print("saved:", out_path)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
