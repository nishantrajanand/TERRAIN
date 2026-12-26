"""Async HTTP client for Ollama's local REST API."""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.schemas.ai import ChatMessage, InstalledModel


class OllamaError(Exception):
    """Base error raised when communicating with Ollama."""


class OllamaConnectionError(OllamaError):
    """Raised when Ollama is not reachable on the configured base URL."""


class OllamaTimeoutError(OllamaError):
    """Raised when a request to Ollama exceeds the configured timeout."""


class OllamaModelNotFoundError(OllamaError):
    """Raised when the requested model is not available in Ollama."""


class OllamaResponseError(OllamaError):
    """Raised when Ollama returns an unexpected status or malformed payload."""


class OllamaClient:
    """Thin, defensive async client for local Ollama inference."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 30.0,
        chat_timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.chat_timeout_seconds = chat_timeout_seconds
        self._transport = transport

    def _create_client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout),
            transport=self._transport,
        )

    async def get_version(self) -> tuple[str | None, float]:
        """Return (ollama_version, latency_ms) by probing /api/version."""
        started = time.perf_counter()
        try:
            async with self._create_client(self.timeout_seconds) as client:
                response = await client.get("/api/version")
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(
                f"Timed out connecting to Ollama at {self.base_url}."
            ) from exc
        except httpx.ConnectError as exc:
            raise OllamaConnectionError(
                f"Cannot reach Ollama at {self.base_url}. Ensure Ollama is installed and running."
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaConnectionError(
                f"HTTP transport error while contacting Ollama at {self.base_url}: {exc}"
            ) from exc

        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        if response.status_code != 200:
            raise OllamaResponseError(
                f"Ollama /api/version returned HTTP {response.status_code}."
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise OllamaResponseError("Ollama returned invalid JSON from /api/version.") from exc
        version = data.get("version")
        return (str(version) if version is not None else None, latency_ms)

    async def list_models(self) -> list[InstalledModel]:
        """Return locally installed models from /api/tags."""
        try:
            async with self._create_client(self.timeout_seconds) as client:
                response = await client.get("/api/tags")
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(
                f"Timed out listing models from Ollama at {self.base_url}."
            ) from exc
        except httpx.ConnectError as exc:
            raise OllamaConnectionError(
                f"Cannot reach Ollama at {self.base_url}. Ensure Ollama is installed and running."
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaConnectionError(
                f"HTTP transport error while listing Ollama models: {exc}"
            ) from exc

        if response.status_code != 200:
            raise OllamaResponseError(
                f"Ollama /api/tags returned HTTP {response.status_code}."
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise OllamaResponseError("Ollama returned invalid JSON from /api/tags.") from exc

        raw_models = payload.get("models")
        if not isinstance(raw_models, list):
            raise OllamaResponseError("Ollama /api/tags payload is missing a 'models' list.")

        models: list[InstalledModel] = []
        for entry in raw_models:
            if not isinstance(entry, dict) or not entry.get("name"):
                continue
            details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
            models.append(
                InstalledModel(
                    name=str(entry["name"]),
                    size_bytes=entry.get("size") if isinstance(entry.get("size"), int) else None,
                    parameter_size=details.get("parameter_size"),
                    quantization_level=details.get("quantization_level"),
                    family=details.get("family"),
                    modified_at=entry.get("modified_at"),
                )
            )
        return models

    async def chat_tools(
        self, *, model: str, messages: list[dict], tools: list[dict], context_length: int, keep_alive: str = "5m"
    ) -> dict[str, Any]:
        payload = {"model": model, "messages": messages, "tools": tools, "stream": False, "think": False,
                   "keep_alive": keep_alive, "options": {"num_ctx": context_length, "temperature": 0.1}}
        try:
            async with self._create_client(self.chat_timeout_seconds) as client:
                response = await client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError("The local model timed out.") from exc
        except httpx.HTTPError as exc:
            raise OllamaConnectionError(f"Cannot reach Ollama at {self.base_url}.") from exc
        if response.status_code == 404:
            raise OllamaModelNotFoundError(f"Model '{model}' is not installed in Ollama.")
        try:
            data = response.json()
        except ValueError as exc:
            raise OllamaResponseError("Ollama returned invalid JSON.") from exc
        if response.status_code != 200 or not isinstance(data.get("message"), dict):
            raise OllamaResponseError(f"Ollama /api/chat failed (HTTP {response.status_code}).")
        return data

    async def chat(
        self,
        *,
        model: str,
        messages: list[ChatMessage],
        context_length: int,
        temperature: float = 0.2,
        keep_alive: str = "5m",
    ) -> dict[str, Any]:
        """Execute a non-streaming local chat completion via /api/chat."""
        payload = {
            "model": model,
            "messages": [m.model_dump() for m in messages],
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "num_ctx": context_length,
                "temperature": temperature,
            },
        }
        try:
            async with self._create_client(self.chat_timeout_seconds) as client:
                response = await client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(
                f"Ollama chat request for model '{model}' timed out."
            ) from exc
        except httpx.ConnectError as exc:
            raise OllamaConnectionError(
                f"Cannot reach Ollama at {self.base_url}. Ensure Ollama is installed and running."
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaConnectionError(
                f"HTTP transport error during Ollama chat request: {exc}"
            ) from exc

        if response.status_code == 404:
            raise OllamaModelNotFoundError(
                f"Model '{model}' is not installed in Ollama. Pull it manually before retrying."
            )
        if response.status_code != 200:
            raise OllamaResponseError(
                f"Ollama /api/chat returned HTTP {response.status_code}."
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise OllamaResponseError("Ollama returned invalid JSON from /api/chat.") from exc

        if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
            raise OllamaResponseError("Ollama /api/chat response is missing 'message'.")
        return data
