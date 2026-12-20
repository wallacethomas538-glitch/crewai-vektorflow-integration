"""Runtime tool registry: binds VektorFlow tool names to free local callables."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import inspect
from typing import Any

from pydantic import create_model

from .errors import SpecError


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    description: str
    func: Callable[..., Any]


class ToolRegistry:
    """Registry of Python callables exposed to crewAI as deterministic tools."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(
        self,
        name: str,
        description: str,
        func: Callable[..., Any],
    ) -> None:
        if not callable(func):
            raise TypeError(f"tool {name!r} must be callable")
        if not name or not name.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"invalid tool name: {name!r}")
        self._tools[name] = RegisteredTool(
            name=name,
            description=description.strip(),
            func=func,
        )

    def register_function(
        self,
        func: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> None:
        tool_name = name or func.__name__
        doc = (description or (func.__doc__ or "")).strip()
        if not doc:
            raise ValueError(f"tool {tool_name!r} requires a description")
        self.register(tool_name, doc, func)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def get(self, name: str) -> RegisteredTool:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise SpecError(
                f"tool {name!r} is not registered in the runtime ToolRegistry"
            ) from exc

    def build(self, name: str, declared_description: str | None = None) -> Any:
        """Build a crewAI ``Tool`` with a pydantic args schema."""
        from crewai.tools.base_tool import Tool

        registered = self.get(name)
        description = registered.description or (declared_description or "")
        if not description:
            raise SpecError(f"tool {name!r} has no description")

        signature = inspect.signature(registered.func)
        fields: dict[str, Any] = {}
        for param_name, param in signature.parameters.items():
            if param_name == "return":
                continue
            if param.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ):
                continue
            annotation = (
                param.annotation
                if param.annotation is not inspect.Parameter.empty
                else Any
            )
            default = (
                ...
                if param.default is inspect.Parameter.empty
                else param.default
            )
            fields[param_name] = (annotation, default)

        schema_name = "".join(part.capitalize() for part in name.split("_") if part)
        args_schema = create_model(f"{schema_name}Args", **fields)
        return Tool(
            name=name,
            description=description,
            func=registered.func,
            args_schema=args_schema,
        )


#: Deterministic demo/e-commerce business tools (offline, no paid data source).
def lookup_order(order_id: str) -> str:
    """Look up the status and contents of an order by id."""
    return f"ORDER[{order_id}]=shipped, items=SKU-42 x2, risk=low"


def lookup_inventory(sku: str) -> str:
    """Check available stock for a SKU."""
    return f"STOCK[{sku}]=12 available, warehouse=EU-1"


def builtin_ecommerce_registry() -> ToolRegistry:
    """Return a registry with deterministic offline e-commerce demo tools."""
    registry = ToolRegistry()
    registry.register_function(lookup_order)
    registry.register_function(lookup_inventory)
    return registry
