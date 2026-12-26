"""Tests for database configuration masking and unreachable PostgreSQL handling."""

from __future__ import annotations

from app.core.config import Settings
from app.database.session import DatabaseManager


def test_database_settings_mask_password():
    settings = Settings(
        postgres_host="localhost",
        postgres_port=5432,
        postgres_db="mirror",
        postgres_user="mirror_user",
        postgres_password="super-secret-password",
    )
    assert settings.is_database_configured is True
    assert "super-secret-password" not in (settings.masked_database_target or "")
    assert "***" in (settings.masked_database_target or "")


def test_database_health_handles_connection_failure_gracefully():
    settings = Settings(
        database_url="postgresql+psycopg://mirror_user:badpass@127.0.0.1:1/mirror",
        database_connect_timeout_seconds=1,
    )
    manager = DatabaseManager(settings)
    health = manager.check_health()
    manager.dispose()

    assert health.configured is True
    assert health.connected is False
    assert health.status == "unavailable"
    assert "badpass" not in (health.target or "")
    assert "badpass" not in health.message


def test_projects_endpoint_graceful_when_db_unconfigured(app, client, unconfigured_db_manager):
    from app.database.session import get_database_manager

    app.dependency_overrides[get_database_manager] = lambda: unconfigured_db_manager
    try:
        response = client.get("/api/v1/projects")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["projects"] == []
    assert body["database_connected"] is False
