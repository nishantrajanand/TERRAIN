"""Health endpoint tests including graceful degradation when DB and Ollama are offline."""

from __future__ import annotations

import httpx

from app.api.deps import get_model_manager
from app.core.config import Settings
from app.database.session import get_database_manager
from app.intelligence.model_manager import ModelManager
from app.intelligence.ollama_client import OllamaClient


def test_health_endpoint_when_dependencies_offline(app, client, test_settings, unconfigured_db_manager):
    async def fail_connect(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    offline_client = OllamaClient(
        base_url=test_settings.ollama_base_url,
        transport=httpx.MockTransport(fail_connect),
    )
    offline_manager = ModelManager(test_settings, offline_client)

    app.dependency_overrides[get_database_manager] = lambda: unconfigured_db_manager
    app.dependency_overrides[get_model_manager] = lambda: offline_manager
    try:
        response = client.get("/api/v1/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["app_name"] == "MIRROR"
    assert body["status"] == "degraded"
    assert body["database"]["status"] == "not_configured"
    assert body["database"]["connected"] is False
    assert body["ollama"]["status"] == "unavailable"
    assert body["ollama"]["reachable"] is False
    assert body["geography"]["default_crs_epsg"] == 4326


def test_database_health_endpoint_unconfigured(app, client, unconfigured_db_manager):
    app.dependency_overrides[get_database_manager] = lambda: unconfigured_db_manager
    try:
        response = client.get("/api/v1/health/database")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    data = response.json()
    assert data["configured"] is False
    assert data["connected"] is False
    assert data["status"] == "not_configured"


def test_root_endpoint_metadata(client):
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "MIRROR"
    assert data["health"] == "/api/v1/health"


def test_request_id_header_attached(client):
    response = client.get("/")
    assert "X-Request-ID" in response.headers
    assert len(response.headers["X-Request-ID"]) > 0
