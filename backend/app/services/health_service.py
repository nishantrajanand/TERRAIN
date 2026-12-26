"""System health aggregation service."""

from __future__ import annotations

from datetime import datetime, timezone

from app import __version__
from app.core.config import Settings
from app.database.session import DatabaseManager
from app.geography.config import get_geography_config
from app.intelligence.model_manager import ModelManager
from app.schemas.common import ComponentState
from app.schemas.health import GeographyConfigSummary, HealthResponse


class HealthService:
    """Aggregates backend, database, local AI, and geography config health."""

    def __init__(
        self,
        settings: Settings,
        db_manager: DatabaseManager,
        model_manager: ModelManager,
    ) -> None:
        self._settings = settings
        self._db_manager = db_manager
        self._model_manager = model_manager

    async def get_health(self) -> HealthResponse:
        db_health = self._db_manager.check_health()
        ollama_summary = await self._model_manager.get_health_summary()
        geo_cfg = get_geography_config(self._settings)

        # TERRAIN remains usable without Ollama or PostgreSQL in Step 0:
        # backend itself is healthy; report 'degraded' only when optional dependencies are down/missing.
        component_states = {db_health.status, ollama_summary.status}
        if component_states == {"ok"}:
            overall: ComponentState = "ok"
        else:
            overall = "degraded"

        return HealthResponse(
            status=overall,
            app_name=self._settings.app_name,
            version=__version__,
            environment=self._settings.app_env,
            timestamp=datetime.now(timezone.utc),
            database=db_health,
            ollama=ollama_summary,
            geography=GeographyConfigSummary(
                default_crs_epsg=geo_cfg.default_crs_epsg,
                tile_source_configured=geo_cfg.tile_source_configured,
                tile_source_type=geo_cfg.tile_source_type,
                osm_attribution=geo_cfg.osm_attribution,
            ),
        )
