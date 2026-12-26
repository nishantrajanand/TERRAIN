"""Declarative tool registry boundary for future TERRAIN AI capabilities.

No tools are registered or executable in Step 0. Future steps will register
strictly typed, permission-checked backend service wrappers here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.intelligence.permissions import AIPermissionPolicy, DEFAULT_PERMISSION_POLICY


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    required_permission: str
    handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class ToolRegistry:
    """Stores approved backend tool definitions with permission gating."""

    def __init__(self, policy: AIPermissionPolicy = DEFAULT_PERMISSION_POLICY) -> None:
        self._policy = policy
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        self._policy.require("tool_execution")
        self._tools[tool.name] = tool

    def list_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(name)
