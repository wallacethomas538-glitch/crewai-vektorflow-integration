"""Thin, free-only adapter from VektorFlow workflow specs to crewAI Flows.

The package is deliberately small and optional-dependency friendly:

* core spec/registry/store/adapter imports only ``crewai`` + ``pydantic``;
* CEL ``when`` conditions use ``cel-python`` (lazy import, free OSS);
* MCP servers use ``crewai.mcp`` configs (lazy import, requires ``mcp``);
* the job API uses FastAPI + uvicorn (optional extra, free OSS);
* Supabase persistence uses the free-tier REST API through ``httpx``
  (optional; local JSON store is the default).

No paid provider, paid API or implicit OpenAI memory analysis is required.
"""

from .adapter import VektorFlowAdapter
from .errors import AdapterError, SpecError
from .registry import ToolRegistry, builtin_ecommerce_registry
from .spec import (
    AgentSpec,
    McpServerSpec,
    StepSpec,
    ToolSpec,
    WorkflowSpec,
)
from .stores import LocalRunStore, RunRecord, RunStore, SupabaseRunStore

__all__ = [
    "AdapterError",
    "AgentSpec",
    "LocalRunStore",
    "McpServerSpec",
    "RunRecord",
    "RunStore",
    "SpecError",
    "StepSpec",
    "SupabaseRunStore",
    "ToolRegistry",
    "ToolSpec",
    "VektorFlowAdapter",
    "WorkflowSpec",
    "builtin_ecommerce_registry",
]
