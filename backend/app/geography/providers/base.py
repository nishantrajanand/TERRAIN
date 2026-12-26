"""Abstract provider contracts so external geo services remain replaceable."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.schemas.geography import AreaDataResponse, BoundingBox, GeocodeResponse


class GeocodingProvider(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identifier for the active geocoding provider."""

    @abstractmethod
    async def search(self, query: str, *, limit: int = 6) -> GeocodeResponse:
        """Resolve a free-text geographical query into candidate locations."""


class VectorDataProvider(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identifier for the active vector data provider."""

    @abstractmethod
    async def fetch_area(
        self,
        bbox: BoundingBox,
        *,
        max_features: int = 1800,
        force_refresh: bool = False,
    ) -> AreaDataResponse:
        """Retrieve buildings, roads, railways, bridges, tunnels, parks, water, and facilities in bbox."""
