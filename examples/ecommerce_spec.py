"""Workflow specification for the order-triage -> stock-check -> reply demo."""

from __future__ import annotations

from vektorflow_crewai import ToolRegistry, WorkflowSpec, builtin_ecommerce_registry


def build_ecommerce_spec() -> WorkflowSpec:
    return WorkflowSpec(
        name="ecommerce-order-triage",
        version="1.0.0",
        description=(
            "Triage an incoming e-commerce order, check stock for the SKU, "
            "then draft a customer reply using the prior step outputs."
        ),
        inputs={
            "order_id": "VF-1001",
            "customer_name": "Alex",
            "sku": "SKU-42",
        },
        tools=[
            {
                "name": "lookup_order",
                "description": "Look up order status, items and risk by order id.",
            },
            {
                "name": "lookup_inventory",
                "description": "Check available warehouse stock for a SKU.",
            },
        ],
        agents=[
            {
                "id": "triage_agent",
                "role": "Order Triage Specialist",
                "goal": "Classify the order status and risk using order lookup data.",
                "backstory": (
                    "You triage e-commerce orders precisely and never invent "
                    "order status without checking the lookup tool."
                ),
                "llm": "default",
                "tools": ["lookup_order"],
                "max_iter": 4,
            },
            {
                "id": "inventory_agent",
                "role": "Inventory Checker",
                "goal": "Confirm stock availability for the requested SKU.",
                "backstory": (
                    "You verify stock with the inventory tool before promising "
                    "fulfilment."
                ),
                "llm": "default",
                "tools": ["lookup_inventory"],
                "max_iter": 4,
            },
            {
                "id": "reply_agent",
                "role": "Customer Support Writer",
                "goal": "Draft a concise, helpful customer reply.",
                "backstory": (
                    "You write clear customer updates grounded only in the "
                    "provided triage and stock context."
                ),
                "llm": "default",
                "max_iter": 2,
            },
        ],
        steps=[
            {
                "id": "triage",
                "agent": "triage_agent",
                "description": (
                    "Triage order ${order_id} for customer ${customer_name}. "
                    "USE_TOOL:lookup_order with order_id=${order_id}. "
                    "Report status, items and risk."
                ),
                "expected_output": "Short order triage summary with status and risk",
            },
            {
                "id": "stock_check",
                "agent": "inventory_agent",
                "depends_on": ["triage"],
                "description": (
                    "Check stock for SKU ${sku} for order ${order_id}. "
                    "USE_TOOL:lookup_inventory with sku=${sku}. "
                    "Report the available quantity."
                ),
                "expected_output": "Stock availability for the SKU",
            },
            {
                "id": "reply_draft",
                "agent": "reply_agent",
                "depends_on": ["triage", "stock_check"],
                "description": (
                    "Draft a concise customer reply to ${customer_name} about "
                    "order ${order_id}, using the triage and stock context below. "
                    "Do not invent facts that are not in the context."
                ),
                "expected_output": "Customer reply draft (3-4 sentences)",
            },
        ],
    )


def build_ecommerce_registry() -> ToolRegistry:
    return builtin_ecommerce_registry()
