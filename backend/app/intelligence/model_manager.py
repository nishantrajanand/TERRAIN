"""Centralized Ollama model configuration and single-LLM availability manager."""

from __future__ import annotations

from app.core.config import Settings
from app.intelligence.ollama_client import (
    OllamaClient,
    OllamaConnectionError,
    OllamaError,
    OllamaTimeoutError,
)
from app.intelligence.permissions import AIPermissionPolicy, DEFAULT_PERMISSION_POLICY
from app.schemas.ai import (
    AIModelsResponse,
    AIStatusResponse,
    AITestResponse,
    InstalledModel,
    ModelPolicy,
)
from app.schemas.health import OllamaHealthSummary


def model_matches(installed_name: str, target_name: str) -> bool:
    """Match Ollama model tags cleanly (e.g., 'nomic-embed-text:latest' matches 'nomic-embed-text')."""
    installed = installed_name.strip().lower()
    target = target_name.strip().lower()
    if installed == target:
        return True
    if ":" not in target and installed == f"{target}:latest":
        return True
    if target.endswith(":latest") and installed == target.removesuffix(":latest"):
        return True
    return False


def is_model_installed(models: list[InstalledModel], target_name: str) -> bool:
    return any(model_matches(model.name, target_name) for model in models)


class ModelManager:
    """Coordinates Ollama health checks and centralized single-LLM model policy."""

    def __init__(
        self,
        settings: Settings,
        client: OllamaClient,
        policy: AIPermissionPolicy = DEFAULT_PERMISSION_POLICY,
    ) -> None:
        self._settings = settings
        self._client = client
        self._policy = policy

    @property
    def policy(self) -> ModelPolicy:
        return ModelPolicy(
            primary_model=self._settings.ollama_model,
            fallback_model=self._settings.ollama_fallback_model,
            embedding_model=self._settings.ollama_embedding_model,
            context_length=self._settings.ollama_context_length,
            max_loaded_llms=self._settings.ollama_max_loaded_llms,
            keep_alive=self._settings.ollama_keep_alive,
            auto_download_enabled=False,
            cloud_ai_required=False,
        )

    def resolve_model_name(self, requested: str | None) -> str:
        """Return requested model name or default configured primary model."""
        if requested is not None and requested.strip():
            return requested.strip()
        return self._settings.ollama_model

    async def get_status(self) -> AIStatusResponse:
        if not self._settings.ollama_enabled:
            return AIStatusResponse(
                status="not_configured",
                enabled=False,
                reachable=False,
                base_url=self._settings.ollama_base_url,
                ollama_version=None,
                selected_model=self._settings.ollama_model,
                model_available=False,
                fallback_model_available=False,
                embedding_model_available=False,
                installed_models=[],
                policy=self.policy,
                permissions=self._policy.as_dict(),
                message="Local AI integration is disabled (OLLAMA_ENABLED=false).",
            )

        try:
            version, _ = await self._client.get_version()
            models = await self._client.list_models()
        except (OllamaConnectionError, OllamaTimeoutError, OllamaError) as exc:
            return AIStatusResponse(
                status="unavailable",
                enabled=True,
                reachable=False,
                base_url=self._settings.ollama_base_url,
                ollama_version=None,
                selected_model=self._settings.ollama_model,
                model_available=False,
                fallback_model_available=False,
                embedding_model_available=False,
                installed_models=[],
                policy=self.policy,
                permissions=self._policy.as_dict(),
                message=str(exc),
            )

        primary_ok = is_model_installed(models, self._settings.ollama_model)
        fallback_ok = is_model_installed(models, self._settings.ollama_fallback_model)
        embed_ok = is_model_installed(models, self._settings.ollama_embedding_model)

        if primary_ok:
            state = "ok"
            message = f"Ollama is reachable and model '{self._settings.ollama_model}' is installed."
        else:
            state = "degraded"
            message = (
                f"Ollama is reachable, but configured model '{self._settings.ollama_model}' "
                "is not installed. No model was downloaded automatically."
            )

        return AIStatusResponse(
            status=state,
            enabled=True,
            reachable=True,
            base_url=self._settings.ollama_base_url,
            ollama_version=version,
            selected_model=self._settings.ollama_model,
            model_available=primary_ok,
            fallback_model_available=fallback_ok,
            embedding_model_available=embed_ok,
            installed_models=models,
            policy=self.policy,
            permissions=self._policy.as_dict(),
            message=message,
        )

    async def get_health_summary(self) -> OllamaHealthSummary:
        status = await self.get_status()
        return OllamaHealthSummary(
            status=status.status,
            enabled=status.enabled,
            reachable=status.reachable,
            base_url=status.base_url,
            selected_model=status.selected_model,
            model_available=status.model_available,
            message=status.message,
        )

    async def list_models_response(self) -> AIModelsResponse:
        status = await self.get_status()
        return AIModelsResponse(
            status=status.status,
            reachable=status.reachable,
            selected_model=status.selected_model,
            models=status.installed_models,
            message=status.message,
        )

    async def test_connection(self, model: str | None = None) -> AITestResponse:
        checked_model = self.resolve_model_name(model)
        if not self._settings.ollama_enabled:
            return AITestResponse(
                ok=False,
                status="not_configured",
                reachable=False,
                base_url=self._settings.ollama_base_url,
                checked_model=checked_model,
                model_available=False,
                latency_ms=None,
                ollama_version=None,
                message="Local AI integration is disabled (OLLAMA_ENABLED=false).",
            )

        try:
            version, latency_ms = await self._client.get_version()
            models = await self._client.list_models()
        except (OllamaConnectionError, OllamaTimeoutError, OllamaError) as exc:
            return AITestResponse(
                ok=False,
                status="unavailable",
                reachable=False,
                base_url=self._settings.ollama_base_url,
                checked_model=checked_model,
                model_available=False,
                latency_ms=None,
                ollama_version=None,
                message=str(exc),
            )

        available = is_model_installed(models, checked_model)
        if available:
            return AITestResponse(
                ok=True,
                status="ok",
                reachable=True,
                base_url=self._settings.ollama_base_url,
                checked_model=checked_model,
                model_available=True,
                latency_ms=latency_ms,
                ollama_version=version,
                message=f"Connection successful. Model '{checked_model}' is available locally.",
            )

        return AITestResponse(
            ok=False,
            status="degraded",
            reachable=True,
            base_url=self._settings.ollama_base_url,
            checked_model=checked_model,
            model_available=False,
            latency_ms=latency_ms,
            ollama_version=version,
            message=(
                f"Connected to Ollama, but model '{checked_model}' is not installed. "
                f"Run 'ollama pull {checked_model}' manually if desired."
            ),
        )
