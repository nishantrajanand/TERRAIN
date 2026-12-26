"""Explicit security permission boundaries for local AI inference.

The LLM must NEVER directly access PostgreSQL, the local filesystem, shell
execution, or external network services. Any future tool calls must pass
through approved backend services and explicit policy checks.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.errors import PermissionDeniedError


@dataclass(frozen=True)
class AIPermissionPolicy:
    """Default-deny capability matrix for the AI layer."""

    chat_inference: bool = True
    database_read: bool = False
    database_write: bool = False
    filesystem_read: bool = False
    filesystem_write: bool = False
    shell_execute: bool = False
    external_network: bool = False
    tool_execution: bool = False

    def as_dict(self) -> dict[str, bool]:
        return {
            "chat_inference": self.chat_inference,
            "database_read": self.database_read,
            "database_write": self.database_write,
            "filesystem_read": self.filesystem_read,
            "filesystem_write": self.filesystem_write,
            "shell_execute": self.shell_execute,
            "external_network": self.external_network,
            "tool_execution": self.tool_execution,
        }

    def require(self, capability: str) -> None:
        """Raise PermissionDeniedError unless the capability is explicitly allowed."""
        allowed = getattr(self, capability, False)
        if not isinstance(allowed, bool) or not allowed:
            raise PermissionDeniedError(
                f"AI capability '{capability}' is denied by the current permission policy.",
                details={"capability": capability},
            )


DEFAULT_PERMISSION_POLICY = AIPermissionPolicy()
