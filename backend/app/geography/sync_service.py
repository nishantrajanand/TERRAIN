"""Reusable ingestion & synchronization pipeline linking Overpass provider to PostGIS."""

from __future__ import annotations

from app.geography.providers.base import VectorDataProvider
from app.geography.repository import GeographyRepository
from app.schemas.geography import AreaDataResponse, BoundingBox, DatabaseSyncSummary


class GeographySyncService:
    """Fetches, validates, deduplicates, and optionally persists OSM area datasets."""

    def __init__(
        self,
        vector_provider: VectorDataProvider,
        repository: GeographyRepository,
    ) -> None:
        self._provider = vector_provider
        self._repository = repository

    async def sync_area(
        self,
        bbox: BoundingBox,
        *,
        max_features: int = 1800,
        force_refresh: bool = False,
        persist_to_db: bool = True,
    ) -> AreaDataResponse:
        area = await self._provider.fetch_area(
            bbox,
            max_features=max_features,
            force_refresh=force_refresh,
        )

        if persist_to_db:
            sync_summary = self._repository.upsert_area_data(area)
        else:
            sync_summary = DatabaseSyncSummary(
                status="skipped",
                persisted=False,
                message="Database persistence skipped for this request.",
            )

        return area.model_copy(update={"database_sync": sync_summary})

    async def refresh_area(
        self,
        bbox: BoundingBox,
        *,
        max_features: int = 1800,
    ) -> AreaDataResponse:
        """Delete stale database records for bbox (if connected) and fetch fresh live data."""
        self._repository.delete_area(bbox)
        return await self.sync_area(
            bbox,
            max_features=max_features,
            force_refresh=True,
            persist_to_db=True,
        )
