"""Tests for AI permission boundaries and context window trimming."""

from __future__ import annotations

import pytest

from app.core.errors import PermissionDeniedError
from app.intelligence.context_manager import ContextManager
from app.intelligence.permissions import DEFAULT_PERMISSION_POLICY
from app.intelligence.tool_registry import ToolDefinition, ToolRegistry
from app.schemas.ai import ChatMessage


def test_default_permission_policy_denies_privileged_capabilities():
    assert DEFAULT_PERMISSION_POLICY.chat_inference is True
    for denied in (
        "database_read",
        "database_write",
        "filesystem_read",
        "filesystem_write",
        "shell_execute",
        "external_network",
        "tool_execution",
    ):
        with pytest.raises(PermissionDeniedError):
            DEFAULT_PERMISSION_POLICY.require(denied)


def test_tool_registry_blocks_registration_in_step_0():
    registry = ToolRegistry(DEFAULT_PERMISSION_POLICY)

    async def noop(args: dict) -> dict:
        return args

    with pytest.raises(PermissionDeniedError):
        registry.register(
            ToolDefinition(
                name="query_db",
                description="Should be blocked",
                required_permission="database_read",
                handler=noop,
            )
        )
    assert registry.list_names() == []


def test_context_manager_preserves_system_prompt_and_trims_old_turns():
    cm = ContextManager(max_context_tokens=256, response_reserve_tokens=64)
    messages = [
        ChatMessage(role="system", content="System rules."),
        *[ChatMessage(role="user", content="x" * 200) for _ in range(10)],
        ChatMessage(role="user", content="Latest message"),
    ]
    fitted = cm.fit_messages(messages)
    assert fitted[0].role == "system"
    assert fitted[-1].content == "Latest message"
    assert len(fitted) < len(messages)
