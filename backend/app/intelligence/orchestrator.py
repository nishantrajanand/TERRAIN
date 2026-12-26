"""AI orchestration boundary (Step 0: local chat only, no tool execution)."""

from __future__ import annotations

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError
from app.intelligence.context_manager import ContextManager
from app.intelligence.conversation_service import ConversationService
from app.intelligence.model_manager import ModelManager, is_model_installed
from app.intelligence.ollama_client import (
    OllamaClient,
    OllamaConnectionError,
    OllamaError,
    OllamaModelNotFoundError,
    OllamaTimeoutError,
)
from app.intelligence.permissions import AIPermissionPolicy, DEFAULT_PERMISSION_POLICY
from app.intelligence.tool_registry import ToolRegistry
from app.schemas.ai import AIChatRequest, AIChatResponse, ChatMessage


class IntelligenceOrchestrator:
    """Routes local AI inference requests through permission and context checks."""

    def __init__(
        self,
        settings: Settings,
        client: OllamaClient,
        model_manager: ModelManager,
        *,
        context_manager: ContextManager | None = None,
        conversation_service: ConversationService | None = None,
        permission_policy: AIPermissionPolicy = DEFAULT_PERMISSION_POLICY,
        tool_registry: ToolRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._client = client
        self._model_manager = model_manager
        self._context_manager = context_manager or ContextManager(
            max_context_tokens=settings.ollama_context_length
        )
        self._conversation_service = conversation_service or ConversationService()
        self._policy = permission_policy
        self._tool_registry = tool_registry or ToolRegistry(permission_policy)

    async def chat(self, request: AIChatRequest) -> AIChatResponse:
        self._policy.require("chat_inference")

        if not self._settings.ollama_enabled:
            raise ServiceUnavailableError(
                "Local AI inference is disabled (OLLAMA_ENABLED=false).",
                code="ollama_disabled",
            )

        target_model = self._model_manager.resolve_model_name(request.model)

        try:
            installed_models = await self._client.list_models()
        except OllamaTimeoutError as exc:
            raise ServiceUnavailableError(str(exc), code="ollama_timeout") from exc
        except OllamaConnectionError as exc:
            raise ServiceUnavailableError(str(exc), code="ollama_unavailable") from exc
        except OllamaError as exc:
            raise ServiceUnavailableError(str(exc), code="ollama_error") from exc

        if not is_model_installed(installed_models, target_model):
            raise ServiceUnavailableError(
                f"Configured model '{target_model}' is not installed in Ollama.",
                code="ollama_model_missing",
                details={"model": target_model, "auto_download": False},
            )

        prepared = self._conversation_service.prepare_messages(request.messages)
        bounded = self._context_manager.fit_messages(prepared)

        try:
            result = await self._client.chat(
                model=target_model,
                messages=bounded,
                context_length=self._settings.ollama_context_length,
                temperature=request.temperature,
                keep_alive=self._settings.ollama_keep_alive,
            )
        except OllamaModelNotFoundError as exc:
            raise ServiceUnavailableError(
                str(exc), code="ollama_model_missing", details={"model": target_model}
            ) from exc
        except OllamaTimeoutError as exc:
            raise ServiceUnavailableError(str(exc), code="ollama_timeout") from exc
        except OllamaConnectionError as exc:
            raise ServiceUnavailableError(str(exc), code="ollama_unavailable") from exc
        except OllamaError as exc:
            raise ServiceUnavailableError(str(exc), code="ollama_error") from exc

        raw_msg = result.get("message", {})
        content = str(raw_msg.get("content", "")).strip() or "(Empty response from model)"
        eval_duration_ns = result.get("eval_duration")
        eval_duration_ms = (
            round(eval_duration_ns / 1_000_000, 1)
            if isinstance(eval_duration_ns, (int, float))
            else None
        )

        return AIChatResponse(
            model=str(result.get("model", target_model)),
            message=ChatMessage(role="assistant", content=content),
            done_reason=result.get("done_reason"),
            context_length=self._settings.ollama_context_length,
            eval_duration_ms=eval_duration_ms,
            prompt_eval_count=result.get("prompt_eval_count"),
            eval_count=result.get("eval_count"),
        )
