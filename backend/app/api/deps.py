"""Dependency providers for FastAPI route handlers."""

from functools import lru_cache

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.database.session import DatabaseManager, get_database_manager
from app.geography.cache import LocalTTLCache
from app.geography.location_store import LocationStore
from app.geography.providers.base import GeocodingProvider, VectorDataProvider
from app.geography.providers.nominatim import NominatimGeocodingProvider
from app.geography.providers.overpass import OverpassVectorProvider
from app.geography.repository import GeographyRepository
from app.geography.sync_service import GeographySyncService
from app.intelligence.model_manager import ModelManager
from app.intelligence.ollama_client import OllamaClient
from app.intelligence.orchestrator import IntelligenceOrchestrator
from app.services.health_service import HealthService
from app.services.project_service import ProjectService


def get_ollama_client(settings: Settings = Depends(get_settings)) -> OllamaClient:
    return OllamaClient(
        base_url=settings.ollama_base_url,
        timeout_seconds=settings.ollama_timeout_seconds,
        chat_timeout_seconds=settings.ollama_chat_timeout_seconds,
    )


def get_model_manager(
    settings: Settings = Depends(get_settings),
    client: OllamaClient = Depends(get_ollama_client),
) -> ModelManager:
    return ModelManager(settings=settings, client=client)


def get_orchestrator(
    settings: Settings = Depends(get_settings),
    client: OllamaClient = Depends(get_ollama_client),
    model_manager: ModelManager = Depends(get_model_manager),
) -> IntelligenceOrchestrator:
    return IntelligenceOrchestrator(
        settings=settings,
        client=client,
        model_manager=model_manager,
    )


def get_health_service(
    settings: Settings = Depends(get_settings),
    db_manager: DatabaseManager = Depends(get_database_manager),
    model_manager: ModelManager = Depends(get_model_manager),
) -> HealthService:
    return HealthService(
        settings=settings,
        db_manager=db_manager,
        model_manager=model_manager,
    )


def get_project_service(
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> ProjectService:
    return ProjectService(db_manager=db_manager)


@lru_cache(maxsize=1)
def _shared_geo_cache() -> LocalTTLCache:
    settings = get_settings()
    return LocalTTLCache(
        cache_dir=settings.geo_cache_dir,
        ttl_seconds=settings.geo_cache_ttl_seconds,
    )


def get_geo_cache() -> LocalTTLCache:
    return _shared_geo_cache()


def get_location_store(settings: Settings = Depends(get_settings)) -> LocationStore:
    return LocationStore(state_file=settings.geo_state_file)


def get_geocoding_provider(
    settings: Settings = Depends(get_settings),
    cache: LocalTTLCache = Depends(get_geo_cache),
) -> GeocodingProvider:
    return NominatimGeocodingProvider(
        base_url=settings.nominatim_base_url,
        user_agent=settings.nominatim_user_agent,
        min_interval_seconds=settings.nominatim_min_interval_seconds,
        timeout_seconds=settings.nominatim_timeout_seconds,
        cache=cache,
    )


def get_vector_provider(
    settings: Settings = Depends(get_settings),
    cache: LocalTTLCache = Depends(get_geo_cache),
) -> VectorDataProvider:
    return OverpassVectorProvider(
        base_url=settings.overpass_base_url,
        fallback_urls=settings.overpass_endpoint_list[1:],
        user_agent=settings.nominatim_user_agent,
        timeout_seconds=settings.overpass_timeout_seconds,
        max_retries=settings.overpass_max_retries,
        retry_backoff_seconds=settings.overpass_retry_backoff_seconds,
        max_area_km2=settings.max_overpass_area_km2,
        cache=cache,
    )


def get_geography_repository(
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> GeographyRepository:
    return GeographyRepository(db_manager=db_manager)


def get_geography_sync_service(
    vector_provider: VectorDataProvider = Depends(get_vector_provider),
    repository: GeographyRepository = Depends(get_geography_repository),
) -> GeographySyncService:
    return GeographySyncService(vector_provider=vector_provider, repository=repository)
