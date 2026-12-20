"""Declarative workflow specification consumed by the VektorFlow adapter."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_IDENTIFIER = r"^[A-Za-z_][A-Za-z0-9_]*$"
_TOOL_NAME = r"^[A-Za-z_][A-Za-z0-9_\-]*$"


class _SpecModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ToolSpec(_SpecModel):
    """A named tool that must be provided by the runtime ToolRegistry."""

    name: str = Field(pattern=_TOOL_NAME)
    description: str = Field(min_length=1)


class McpServerSpec(_SpecModel):
    """MCP server configuration (secrets are read from env via ``${VAR}``)."""

    transport: Literal["stdio", "http", "sse"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    cache_tools_list: bool = False

    @model_validator(mode="after")
    def _validate_transport_fields(self) -> McpServerSpec:
        if self.transport == "stdio":
            if not self.command:
                raise ValueError("stdio MCP servers require command")
            if self.url or self.headers:
                raise ValueError("stdio MCP servers cannot set url/headers")
        else:
            if not self.url:
                raise ValueError(f"{self.transport} MCP servers require url")
            if self.command or self.args or self.env:
                raise ValueError(
                    f"{self.transport} MCP servers cannot set command/args/env"
                )
        return self


class AgentSpec(_SpecModel):
    """An agent participating in a workflow step."""

    id: str = Field(pattern=_IDENTIFIER)
    role: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    backstory: str = Field(min_length=1)
    llm: str = Field(default="default", min_length=1)
    tools: list[str] = Field(default_factory=list)
    mcps: list[str] = Field(default_factory=list)
    max_iter: int = Field(default=3, ge=1, le=20)

    @field_validator("tools", "mcps")
    @classmethod
    def _unique_names(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("duplicate entries are not allowed")
        return values


class StepSpec(_SpecModel):
    """One Flow step executed by an agent and crewAI Crew/Task."""

    id: str = Field(pattern=_IDENTIFIER)
    agent: str = Field(pattern=_IDENTIFIER)
    description: str = Field(min_length=1)
    expected_output: str = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list)
    when: str | None = Field(
        default=None,
        description=(
            "Optional CEL boolean expression over state/outputs "
            "(requires the free cel-python package)."
        ),
    )
    include_context: bool = Field(
        default=True,
        description="Append outputs of depends_on steps to the task description.",
    )

    @field_validator("depends_on")
    @classmethod
    def _unique_dependencies(cls, values: list[str]) -> list[str]:
        if len(set(values)) != len(values):
            raise ValueError("depends_on contains duplicates")
        return values


class WorkflowSpec(_SpecModel):
    """A serializable VektorFlow workflow compiled to a crewAI Flow."""

    name: str = Field(min_length=1)
    version: str = Field(default="0.1.0", min_length=1)
    description: str = ""
    inputs: dict[str, Any] = Field(default_factory=dict)
    tools: list[ToolSpec] = Field(default_factory=list)
    mcp_servers: dict[str, McpServerSpec] = Field(default_factory=dict)
    agents: list[AgentSpec] = Field(min_length=1)
    steps: list[StepSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_references_and_graph(self) -> WorkflowSpec:
        tool_names = [t.name for t in self.tools]
        if len(set(tool_names)) != len(tool_names):
            raise ValueError("duplicate tool names")

        agent_ids = [a.id for a in self.agents]
        if len(set(agent_ids)) != len(agent_ids):
            raise ValueError("duplicate agent ids")
        agent_map = {a.id: a for a in self.agents}

        for agent in self.agents:
            missing_tools = [t for t in agent.tools if t not in tool_names]
            if missing_tools:
                raise ValueError(
                    f"agent {agent.id!r} references undeclared tools: {missing_tools}"
                )
            missing_mcps = [m for m in agent.mcps if m not in self.mcp_servers]
            if missing_mcps:
                raise ValueError(
                    f"agent {agent.id!r} references undeclared MCP servers: "
                    f"{missing_mcps}"
                )

        step_ids = [s.id for s in self.steps]
        if len(set(step_ids)) != len(step_ids):
            raise ValueError("duplicate step ids")
        step_set = set(step_ids)
        for step in self.steps:
            if step.agent not in agent_map:
                raise ValueError(
                    f"step {step.id!r} references unknown agent {step.agent!r}"
                )
            missing_deps = [d for d in step.depends_on if d not in step_set]
            if missing_deps:
                raise ValueError(
                    f"step {step.id!r} depends on unknown steps: {missing_deps}"
                )
            if step.id in step.depends_on:
                raise ValueError(f"step {step.id!r} cannot depend on itself")

        # Cycle detection (Kahn's algorithm) so Flow listeners cannot deadlock.
        indegree = {s.id: len(s.depends_on) for s in self.steps}
        children: dict[str, list[str]] = {s.id: [] for s in self.steps}
        for step in self.steps:
            for dep in step.depends_on:
                children[dep].append(step.id)
        queue = [sid for sid, degree in indegree.items() if degree == 0]
        visited = 0
        while queue:
            current = queue.pop()
            visited += 1
            for child in children[current]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child)
        if visited != len(self.steps):
            raise ValueError("workflow step dependency graph contains a cycle")
        return self

    def step_map(self) -> dict[str, StepSpec]:
        return {s.id: s for s in self.steps}

    def agent_map(self) -> dict[str, AgentSpec]:
        return {a.id: a for a in self.agents}
