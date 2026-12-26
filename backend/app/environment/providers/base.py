"""Abstract environmental provider interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.schemas.environment import (
    AirQualityResponse,
    NoiseResponse,
    TemperatureHeatResponse,
    WeatherResponse,
)


class WeatherProvider(ABC):
    @abstractmethod
    async def fetch_weather(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> WeatherResponse:
        """Fetch current weather, recent hourly history, and forecast timeline."""


class AirQualityProvider(ABC):
    @abstractmethod
    async def fetch_air_quality(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> AirQualityResponse:
        """Fetch pollutant measurements/estimates and stations near lat/lon."""


class TemperatureHeatProvider(ABC):
    @abstractmethod
    async def fetch_temperature_heat(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> TemperatureHeatResponse:
        """Fetch air temperature, surface temp proxy, and spatial heat grid."""


class NoiseProvider(ABC):
    @abstractmethod
    async def fetch_noise(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> NoiseResponse:
        """Fetch calibrated dB noise monitoring stations when genuinely available."""
