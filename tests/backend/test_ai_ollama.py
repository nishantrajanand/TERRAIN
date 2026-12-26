"""Tests for Ollama connection manager, missing models, timeouts, and basic chat."""

from __future__ import annotations

import httpx

from app.api.deps import get_model_manager, get_orchestrator
from app.intelligence.model_manager import ModelManager, model_matches
from app.intelligence.ollama_client import OllamaClient
from app.intelligence.orchestrator import IntelligenceOrchestrator


def test_model_matches_helper():
    assert model_matches("qwen3:8b", "qwen3:8b") is True
    assert model_matches("qwen3:4b", "qwen3:8b") is False
    assert model_matches("nomic-embed-text:latest", "nomic-embed-text") is True
    assert model_matches("nomic-embed-text", "nomic-embed-text:latest") is True


def test_ai_status_handles_ollama_offline(app, client, test_settings):
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    offline_client = OllamaClient(
        test_settings.ollama_base_url,
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_model_manager] = lambda: ModelManager(test_settings, offline_client)
    try:
        response = client.get("/api/v1/ai/status")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "unavailable"
    assert data["reachable"] is False
    assert data["model_available"] is False
    assert data["policy"]["auto_download_enabled"] is False
    assert data["policy"]["cloud_ai_required"] is False


def test_ai_status_detects_missing_primary_model(app, client, test_settings):
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "qwen3:4b",
                            "size": 2500000000,
                            "details": {"parameter_size": "4B", "quantization_level": "Q4_K_M"},
                        },
                        {
                            "name": "nomic-embed-text:latest",
                            "size": 274000000,
                            "details": {"family": "nomic-bert"},
                        },
                    ]
                },
            )
        return httpx.Response(404)

    mock_client = OllamaClient(
        test_settings.ollama_base_url,
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_model_manager] = lambda: ModelManager(test_settings, mock_client)
    try:
        response = client.get("/api/v1/ai/status")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["reachable"] is True
    assert data["ollama_version"] == "0.6.0"
    assert data["model_available"] is False
    assert data["fallback_model_available"] is True
    assert data["embedding_model_available"] is True


def test_ai_test_connection_reports_model_ready(app, client, test_settings):
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.6.0"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "size": 5000000000}]})
        return httpx.Response(404)

    mock_client = OllamaClient(
        test_settings.ollama_base_url,
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_model_manager] = lambda: ModelManager(test_settings, mock_client)
    try:
        response = client.post("/api/v1/ai/test", json={})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["status"] == "ok"
    assert data["model_available"] is True
    assert data["checked_model"] == "qwen3:8b"
    assert data["latency_ms"] is not None


def test_ai_chat_returns_503_when_model_missing(app, client, test_settings):
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(500)

    mock_client = OllamaClient(
        test_settings.ollama_base_url,
        transport=httpx.MockTransport(handler),
    )
    manager = ModelManager(test_settings, mock_client)
    orchestrator = IntelligenceOrchestrator(test_settings, mock_client, manager)
    app.dependency_overrides[get_orchestrator] = lambda: orchestrator
    try:
        response = client.post(
            "/api/v1/ai/chat",
            json={"messages": [{"role": "user", "content": "Hello"}]},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    data = response.json()
    assert data["error"]["code"] == "ollama_model_missing"


def test_ai_chat_returns_503_on_timeout(app, client, test_settings):
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    mock_client = OllamaClient(
        test_settings.ollama_base_url,
        transport=httpx.MockTransport(handler),
    )
    manager = ModelManager(test_settings, mock_client)
    orchestrator = IntelligenceOrchestrator(test_settings, mock_client, manager)
    app.dependency_overrides[get_orchestrator] = lambda: orchestrator
    try:
        response = client.post(
            "/api/v1/ai/chat",
            json={"messages": [{"role": "user", "content": "Hello"}]},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ollama_timeout"


def test_ai_chat_success_respects_context_length(app, client, test_settings):
    captured_payload: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        if request.url.path == "/api/chat":
            import json

            captured_payload.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "model": "qwen3:8b",
                    "message": {"role": "assistant", "content": "Local connectivity OK."},
                    "done_reason": "stop",
                    "eval_duration": 250_000_000,
                    "prompt_eval_count": 20,
                    "eval_count": 5,
                },
            )
        return httpx.Response(404)

    mock_client = OllamaClient(
        test_settings.ollama_base_url,
        transport=httpx.MockTransport(handler),
    )
    manager = ModelManager(test_settings, mock_client)
    orchestrator = IntelligenceOrchestrator(test_settings, mock_client, manager)
    app.dependency_overrides[get_orchestrator] = lambda: orchestrator
    try:
        response = client.post(
            "/api/v1/ai/chat",
            json={"messages": [{"role": "user", "content": "Ping"}]},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["message"]["content"] == "Local connectivity OK."
    assert body["context_length"] == 4096
    assert captured_payload["stream"] is False
    assert captured_payload["options"]["num_ctx"] == 4096
