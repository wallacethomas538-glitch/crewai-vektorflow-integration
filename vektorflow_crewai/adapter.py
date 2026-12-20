"""Compile a VektorFlow WorkflowSpec into a crewAI Flow and execute it."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from .errors import AdapterError, SpecError
from .registry import ToolRegistry
from .spec import AgentSpec, McpServerSpec, StepSpec, WorkflowSpec
from .stores import LocalRunStore, RunRecord, RunStore


_TEMPLATE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_.]*)\}")
_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _jsonable(value: Any) -> Any:
    """Best-effort conversion to JSON-compatible data for records/CEL."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        try:
            return _jsonable(value.model_dump(mode="json"))
        except Exception:
            return str(value)
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return str(value)


def _expand_env(mapping: Mapping[str, str], *, field: str) -> dict[str, str]:
    expanded: dict[str, str] = {}
    for key, value in mapping.items():
        def replace(match: re.Match[str]) -> str:
            env_name = match.group(1)
            if env_name not in os.environ:
                raise SpecError(
                    f"{field}.{key} references unset environment variable "
                    f"{env_name}"
                )
            return os.environ[env_name]

        expanded[key] = _ENV_REF.sub(replace, value)
    return expanded


def _render_template(template: str, values: Mapping[str, Any]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise AdapterError(f"unresolved template variable: ${{{key}}}")
        value = values[key]
        if isinstance(value, str):
            return value
        return json.dumps(_jsonable(value), ensure_ascii=False, sort_keys=True)

    return _TEMPLATE.sub(replace, template)


class VektorFlowAdapter:
    """Runs declarative VektorFlow workflows on crewAI's Flow engine."""

    def __init__(
        self,
        spec: WorkflowSpec | Mapping[str, Any],
        *,
        registry: ToolRegistry | None = None,
        llms: Mapping[str, Any] | None = None,
        store: RunStore | None = None,
        default_llm: Any | None = None,
    ) -> None:
        try:
            self.spec = (
                spec
                if isinstance(spec, WorkflowSpec)
                else WorkflowSpec.model_validate(spec)
            )
        except ValidationError as exc:
            raise SpecError(f"invalid workflow spec: {exc}") from exc

        self.registry = registry or ToolRegistry()
        self._llms: dict[str, Any] = dict(llms or {})
        if default_llm is not None:
            self._llms.setdefault("default", default_llm)
        self.store: RunStore = store or LocalRunStore(
            Path.home() / ".vektorflow" / "runs"
        )
        self._validate_runtime()

    # -- validation/build helpers -----------------------------------------
    def _validate_runtime(self) -> None:
        spec = self.spec
        for agent in spec.agents:
            if agent.llm not in self._llms:
                raise SpecError(
                    f"agent {agent.id!r} requires llm key {agent.llm!r}; "
                    f"available: {sorted(self._llms)}"
                )
            for tool_name in agent.tools:
                self.registry.get(tool_name)

        cel_steps = [step for step in spec.steps if step.when]
        if cel_steps:
            try:
                from crewai.flow.expressions import Expression
            except Exception as exc:
                raise SpecError(
                    "CEL 'when' conditions require the free cel-python package"
                ) from exc
            for step in cel_steps:
                try:
                    Expression(step.when or "").validate_expression(
                        allowed_roots={"state", "outputs"},
                        source=f"steps.{step.id}.when",
                    )
                except Exception as exc:
                    raise SpecError(
                        f"invalid CEL in step {step.id!r}: {exc}"
                    ) from exc

    def _llm_for(self, agent: AgentSpec) -> Any:
        try:
            return self._llms[agent.llm]
        except KeyError as exc:
            raise SpecError(f"missing LLM {agent.llm!r}") from exc

    def _mcp_configs_for(self, agent: AgentSpec) -> list[Any]:
        if not agent.mcps:
            return []
        try:
            from crewai.mcp.config import (
                MCPServerHTTP,
                MCPServerSSE,
                MCPServerStdio,
            )
        except Exception as exc:
            raise SpecError(
                "MCP agents require the free mcp package (crewai mcp extra)"
            ) from exc
        configs: list[Any] = []
        for server_id in agent.mcps:
            server: McpServerSpec = self.spec.mcp_servers[server_id]
            if server.transport == "stdio":
                configs.append(
                    MCPServerStdio(
                        command=server.command or "",
                        args=list(server.args),
                        env=(
                            _expand_env(server.env, field=f"mcp_servers.{server_id}.env")
                            or None
                        ),
                        cache_tools_list=server.cache_tools_list,
                    )
                )
            elif server.transport == "http":
                configs.append(
                    MCPServerHTTP(
                        url=server.url or "",
                        headers=(
                            _expand_env(
                                server.headers,
                                field=f"mcp_servers.{server_id}.headers",
                            )
                            or None
                        ),
                        cache_tools_list=server.cache_tools_list,
                    )
                )
            else:
                configs.append(
                    MCPServerSSE(
                        url=server.url or "",
                        headers=(
                            _expand_env(
                                server.headers,
                                field=f"mcp_servers.{server_id}.headers",
                            )
                            or None
                        ),
                        cache_tools_list=server.cache_tools_list,
                    )
                )
        return configs

    def build_flow_class(
        self,
        *,
        records: list[dict[str, Any]] | None = None,
    ) -> type:
        """Compile the spec into a crewAI Flow subclass.

        ``_skip_auto_memory = True`` is intentional: crewAI Flow otherwise
        auto-creates a LanceDB Memory whose default LLM/embedder point at paid
        OpenAI. VektorFlow is free-only, so implicit paid memory is disabled;
        callers can still attach explicit free memory to the Flow instance.
        """
        from crewai.flow import Flow, and_, listen, start

        step_records = records if records is not None else []
        namespace: dict[str, Any] = {"_skip_auto_memory": True}
        safe_name = re.sub(r"[^A-Za-z0-9_]", "_", self.spec.name)
        if not safe_name or safe_name[0].isdigit():
            safe_name = f"Workflow_{safe_name}"

        for step in self.spec.steps:
            fn = self._make_step_method(step, step_records)
            fn.__name__ = step.id
            fn.__qualname__ = f"VektorFlow_{safe_name}.{step.id}"
            fn.__doc__ = f"VektorFlow step {step.id}"
            if step.depends_on:
                condition: Any = (
                    step.depends_on[0]
                    if len(step.depends_on) == 1
                    else and_(*step.depends_on)
                )
                namespace[step.id] = listen(condition)(fn)
            else:
                namespace[step.id] = start()(fn)

        return type(f"VektorFlow_{safe_name}", (Flow,), namespace)

    def _make_step_method(
        self,
        step: StepSpec,
        records: list[dict[str, Any]],
    ) -> Callable[..., Any]:
        adapter = self

        def method(flow_instance: Any, *args: Any, **kwargs: Any) -> Any:
            return adapter._execute_step(flow_instance, step, records)

        return method

    def _execute_step(
        self,
        flow_instance: Any,
        step: StepSpec,
        records: list[dict[str, Any]],
    ) -> Any:
        started = time.perf_counter()
        state = flow_instance.state
        outputs = state.setdefault("outputs", {})
        if not isinstance(outputs, dict):
            outputs = {}
            state["outputs"] = outputs

        record: dict[str, Any] = {
            "id": step.id,
            "agent": step.agent,
            "status": "running",
        }
        records.append(record)

        if step.when:
            from crewai.flow.expressions import Expression

            context = {
                "state": _jsonable(dict(state)),
                "outputs": _jsonable(dict(outputs)),
            }
            try:
                condition = Expression(step.when, context=context).evaluate()
            except Exception as exc:
                record.update(
                    status="failed",
                    error=f"CEL evaluation failed: {exc}",
                    latency_s=round(time.perf_counter() - started, 4),
                )
                raise AdapterError(record["error"]) from exc
            if not isinstance(condition, bool):
                error = (
                    f"CEL condition for step {step.id!r} must evaluate to bool, "
                    f"got {type(condition).__name__}"
                )
                record.update(
                    status="failed",
                    error=error,
                    latency_s=round(time.perf_counter() - started, 4),
                )
                raise AdapterError(error)
            if not condition:
                outputs[step.id] = None
                state.setdefault("step_status", {})[step.id] = "skipped"
                record.update(
                    status="skipped",
                    output=None,
                    latency_s=round(time.perf_counter() - started, 4),
                )
                return None

        agent_spec = self.spec.agent_map()[step.agent]
        template_values: dict[str, Any] = {
            **self.spec.inputs,
            **{k: v for k, v in state.items() if k not in {"outputs", "id"}},
        }
        for output_id, output_value in outputs.items():
            template_values[f"steps.{output_id}"] = output_value

        description = _render_template(step.description, template_values)
        expected_output = _render_template(step.expected_output, template_values)
        if step.include_context and step.depends_on:
            blocks = []
            for dep in step.depends_on:
                val = outputs.get(dep)
                rendered = val if isinstance(val, str) else json.dumps(
                    _jsonable(val), ensure_ascii=False
                )
                blocks.append(f"- {dep}: {rendered}")
            description += "\n\nContext from previous steps:\n" + "\n".join(blocks)

        try:
            from crewai import Agent, Crew, Task

            declared_tools = {t.name: t.description for t in self.spec.tools}
            tools = [
                self.registry.build(name, declared_tools.get(name))
                for name in agent_spec.tools
            ]
            mcps = self._mcp_configs_for(agent_spec)
            agent = Agent(
                role=agent_spec.role,
                goal=agent_spec.goal,
                backstory=agent_spec.backstory,
                llm=self._llm_for(agent_spec),
                tools=tools,
                mcps=mcps or None,
                max_iter=agent_spec.max_iter,
                verbose=False,
            )
            task = Task(
                description=description,
                expected_output=expected_output,
                agent=agent,
            )
            crew = Crew(agents=[agent], tasks=[task], verbose=False)
            result = crew.kickoff()
            output = result.raw
            if not isinstance(output, str):
                output = json.dumps(_jsonable(output), ensure_ascii=False)
        except Exception as exc:
            record.update(
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
                latency_s=round(time.perf_counter() - started, 4),
            )
            raise

        outputs[step.id] = output
        state.setdefault("step_status", {})[step.id] = "succeeded"
        usage: Any = None
        try:
            usage_obj = getattr(result, "token_usage", None)
            if usage_obj is not None:
                usage = _jsonable(
                    usage_obj.model_dump()
                    if hasattr(usage_obj, "model_dump")
                    else usage_obj
                )
        except Exception:
            usage = None
        record.update(
            status="succeeded",
            output=output,
            latency_s=round(time.perf_counter() - started, 4),
            token_usage=usage,
        )
        return output

    # -- execution --------------------------------------------------------
    def run(
        self,
        inputs: Mapping[str, Any] | None = None,
        *,
        run_id: str | None = None,
        raise_on_error: bool = False,
    ) -> RunRecord:
        run_inputs = {**self.spec.inputs, **dict(inputs or {})}
        rid = run_id or (
            f"{_utcnow().strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:10]}"
        )
        record = RunRecord(
            run_id=rid,
            workflow=self.spec.name,
            workflow_version=self.spec.version,
            status="queued",
            inputs=_jsonable(run_inputs),
        )
        self.store.save(record)

        record.status = "running"
        record.started_at = _utcnow()
        self.store.save(record)
        records: list[dict[str, Any]] = []
        flow = None
        flow_result: Any = None
        started = time.perf_counter()
        error: BaseException | None = None
        try:
            flow_cls = self.build_flow_class(records=records)
            flow = flow_cls()
            flow_result = flow.kickoff(inputs=run_inputs)
            state = flow.state
            outputs = state.get("outputs", {}) if isinstance(state, dict) else {}
            final_output = None
            for step in self.spec.steps:
                if outputs.get(step.id) is not None:
                    final_output = outputs.get(step.id)
            if final_output is None and flow_result is not None:
                final_output = flow_result
            record.outputs = _jsonable(outputs)
            record.final_output = _jsonable(final_output)
            record.metadata = {
                "state": _jsonable(dict(state) if isinstance(state, dict) else {}),
                "flow_result": _jsonable(flow_result),
                "backend": "crewai.Flow",
            }
            record.status = "succeeded"
        except Exception as exc:  # noqa: BLE001 - persisted as failed run
            error = exc
            record.status = "failed"
            record.error = f"{type(exc).__name__}: {exc}"
            if flow is not None and isinstance(getattr(flow, "state", None), dict):
                state = flow.state
                record.outputs = _jsonable(state.get("outputs", {}))
                record.metadata = {
                    "state": _jsonable(dict(state)),
                    "backend": "crewai.Flow",
                }
        finally:
            record.steps = _jsonable(records)
            record.finished_at = _utcnow()
            record.duration_s = round(time.perf_counter() - started, 4)
            self.store.save(record)

        if error is not None and raise_on_error:
            raise error
        return record
