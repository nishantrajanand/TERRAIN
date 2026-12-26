"""Minimal conversation preparation helper for Step 0 local chat testing."""

from __future__ import annotations

from app.schemas.ai import ChatMessage

STEP_0_SYSTEM_PROMPT = (
    "You are TERRAIN's local AI connectivity check assistant running via Ollama. "
    "This basic route has no map tools. For map or session questions, say the frontend that sent this "
    "is probably outdated: close old dev servers and reload. "
    "This is Step 0 (project foundation). You do not have access to a database, "
    "filesystem, live GIS layers, simulations, or external APIs yet. "
    "Answer concisely and never fabricate real-world city measurements or sensor data."
)


class ConversationService:
    """Prepares chat message sequences without persisting unapproved transcripts."""

    def __init__(self, default_system_prompt: str = STEP_0_SYSTEM_PROMPT) -> None:
        self._default_system_prompt = default_system_prompt

    def prepare_messages(self, messages: list[ChatMessage]) -> list[ChatMessage]:
        has_system = any(m.role == "system" for m in messages)
        if has_system:
            return list(messages)
        return [ChatMessage(role="system", content=self._default_system_prompt), *messages]
