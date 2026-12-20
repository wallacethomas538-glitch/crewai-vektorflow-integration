"""Exceptions raised by the VektorFlow crewAI adapter."""

from __future__ import annotations


class AdapterError(RuntimeError):
    """Base error for adapter compilation/execution failures."""


class SpecError(AdapterError):
    """Invalid spec, missing runtime dependency or unresolved reference."""
