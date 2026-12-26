"""Shared pytest fixtures for MIRROR backend tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.database.session import DatabaseManager
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        app_env="test",
        ollama_enabled=True,
        ollama_base_url="http://localhost:11434",
        ollama_model="qwen3:8b",
        ollama_fallback_model="qwen3:4b",
        ollama_embedding_model="nomic-embed-text",
        ollama_context_length=4096,
        postgres_host="",
        postgres_db="",
        postgres_user="",
        postgres_password="",
        database_url="",
    )


@pytest.fixture
def unconfigured_db_manager(test_settings: Settings) -> DatabaseManager:
    return DatabaseManager(test_settings)


@pytest.fixture
def app(test_settings: Settings):
    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
