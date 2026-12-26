"""Context window budget management for local LLM inference."""

from __future__ import annotations

from app.schemas.ai import ChatMessage

# Conservative chars-per-token heuristic used only for local budget trimming.
_CHARS_PER_TOKEN_ESTIMATE = 3.5


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(len(text) / _CHARS_PER_TOKEN_ESTIMATE) + 1)


class ContextManager:
    """Trims conversation history to fit the configured local context window."""

    def __init__(self, max_context_tokens: int = 4096, response_reserve_tokens: int = 512) -> None:
        self.max_context_tokens = max_context_tokens
        self.response_reserve_tokens = min(response_reserve_tokens, max_context_tokens // 4)

    @property
    def prompt_budget_tokens(self) -> int:
        return max(128, self.max_context_tokens - self.response_reserve_tokens)

    def fit_messages(self, messages: list[ChatMessage]) -> list[ChatMessage]:
        """Preserve system prompt(s) and keep the most recent turns within budget."""
        system_messages = [m for m in messages if m.role == "system"]
        dialog_messages = [m for m in messages if m.role != "system"]

        used_tokens = sum(estimate_tokens(m.content) + 4 for m in system_messages)
        kept_dialog: list[ChatMessage] = []

        for msg in reversed(dialog_messages):
            cost = estimate_tokens(msg.content) + 4
            if kept_dialog and used_tokens + cost > self.prompt_budget_tokens:
                break
            kept_dialog.append(msg)
            used_tokens += cost

        kept_dialog.reverse()
        return [*system_messages, *kept_dialog]
