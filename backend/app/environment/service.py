"""Orchestrating service for Step 5 Environmental Intelligence (failure-isolated)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import Settings
from app.environment.providers.noise import DefaultNoiseProvider
from app.environment.providers.open_meteo import OPEN_METEO_ATTRIBUTION, OpenMeteoClient
from app.environment.providers.openaq import OPENAQ_ATTRIBUTION, OpenAQv3Provider
from app.geography.cache import LocalTTLCache
from app.schemas.environment import (
    AirQualityResponse,
    EnvironmentAnalyticsResponse,
    EnvironmentalObservation,
    EnvironmentalProviderMeta,
    EnvironmentalStation,
    EnvironmentStatusResponse,
    NoiseResponse,
    TemperatureHeatResponse,
    WeatherResponse,
)

APPROVED_ENVIRONMENT_AI_TOOLS = [
    "get_air_quality",
    "get_weather",
    "get_temperature_heat",
    "get_noise_status",
    "get_highest_pm25_station",
    "get_environment_history",
]


class EnvironmentService:
    """Coordinates weather, AQ, heat grid, optional OpenAQ, and noise providers."""

    def __init__(self, settings: Settings, *, open_meteo: OpenMeteoClient | None = None) -> None:
        self._settings = settings
        cache_dir = Path(settings.geo_cache_dir) / "env"
        weather_cache = LocalTTLCache(cache_dir, ttl_seconds=settings.env_weather_cache_ttl_seconds)
        aq_cache = LocalTTLCache(cache_dir, ttl_seconds=settings.env_aq_cache_ttl_seconds)
        self._open_meteo = open_meteo or OpenMeteoClient(
            weather_url=settings.open_meteo_weather_url,
            aq_url=settings.open_meteo_aq_url,
            timeout_seconds=settings.env_timeout_seconds,
            weather_cache=weather_cache,
            aq_cache=aq_cache,
        )
        self._openaq = OpenAQv3Provider(
            api_key=settings.openaq_api_key,
            base_url=settings.openaq_base_url,
            timeout_seconds=min(settings.env_timeout_seconds, 10.0),
        )
        self._noise = DefaultNoiseProvider()

    def get_providers(self) -> list[EnvironmentalProviderMeta]:
        return [
            EnvironmentalProviderMeta(
                id="open_meteo_weather",
                name="Open-Meteo Weather API",
                domain="weather",
                endpoint=self._settings.open_meteo_weather_url,
                key_required=False,
                status="available",
                default_provenance="estimated",
                license_note="CC BY 4.0 data attribution required. Free public API is non-commercial use only; commercial use requires a paid plan or self-hosting.",
                coverage_note="Global (~9 km NWP model; hourly history + forecast).",
                attribution=OPEN_METEO_ATTRIBUTION,
                rate_limit_note="Free tier: 600/min, 5,000/hr, 10,000/day per IP; cached locally at 0.02° grid.",
                non_commercial_only=True,
            ),
            EnvironmentalProviderMeta(
                id="open_meteo_aq",
                name="Open-Meteo Air Quality (CAMS)",
                domain="air_quality",
                endpoint=self._settings.open_meteo_aq_url,
                key_required=False,
                status="available",
                default_provenance="estimated",
                license_note="CC BY 4.0 data attribution required. Free public API is non-commercial use only; commercial use requires a paid plan or self-hosting.",
                coverage_note="Global (PM2.5, PM10, NO2, SO2, CO, O3, US/EU AQI; ~11–40 km).",
                attribution=OPEN_METEO_ATTRIBUTION,
                rate_limit_note="Free tier: 600/min, 5,000/hr, 10,000/day per IP; cached locally at 0.02° grid.",
                non_commercial_only=True,
            ),
            EnvironmentalProviderMeta(
                id="open_meteo_heat_grid",
                name="Open-Meteo Spatial Heat Grid (3×3)",
                domain="temperature_heat",
                endpoint=self._settings.open_meteo_weather_url,
                key_required=False,
                status="available",
                default_provenance="estimated",
                license_note="CC BY 4.0 data attribution required. Free public API is non-commercial use only; commercial use requires a paid plan or self-hosting.",
                coverage_note="Global regional comparison (~4.4 km spacing; air 2 m & soil 0 cm — not satellite LST or building-level).",
                attribution=OPEN_METEO_ATTRIBUTION,
                rate_limit_note="Free tier: 600/min, 5,000/hr, 10,000/day per IP; cached locally at 0.02° grid.",
                non_commercial_only=True,
            ),
            EnvironmentalProviderMeta(
                id="openaq_v3",
                name="OpenAQ v3 Ground Stations",
                domain="air_quality",
                endpoint=self._settings.openaq_base_url,
                key_required=True,
                status="available" if self._openaq.configured else "key_unset",
                default_provenance="source_reported",
                license_note="OpenAQ contributor licenses; X-API-Key required (v2 retired HTTP 410). Source-reported station metadata is unvalidated/calibration unknown unless independently verified.",
                coverage_note="Physical monitoring stations where registered.",
                attribution=OPENAQ_ATTRIBUTION,
                rate_limit_note="Keyed API limits apply per account.",
                non_commercial_only=False,
            ),
            EnvironmentalProviderMeta(
                id="noise_monitoring",
                name="Calibrated Noise Sensor Feed",
                domain="noise",
                endpoint="unconfigured",
                key_required=False,
                status="unavailable",
                default_provenance="unavailable",
                license_note="No global keyless calibrated dB API available (NYC 311 is complaints only, not dB).",
                coverage_note="UNAVAILABLE until a city dB sensor feed is configured.",
                attribution="No provider configured",
                rate_limit_note="N/A",
                non_commercial_only=False,
            ),
        ]

    def get_status(self) -> EnvironmentStatusResponse:
        return EnvironmentStatusResponse(
            module="environment",
            providers=self.get_providers(),
            approved_ai_tools=list(APPROVED_ENVIRONMENT_AI_TOOLS),
        )

    async def get_weather(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> WeatherResponse:
        return await self._open_meteo.fetch_weather(lat, lon, location_name=location_name)

    async def get_air_quality(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> AirQualityResponse:
        aq = await self._open_meteo.fetch_air_quality(lat, lon, location_name=location_name)
        if self._openaq.configured:
            extra_stations = await self._openaq.fetch_stations(lat, lon)
            if extra_stations:
                aq.stations.extend(extra_stations)
        return aq

    async def get_temperature(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> TemperatureHeatResponse:
        return await self._open_meteo.fetch_temperature_heat(lat, lon, location_name=location_name)

    async def get_noise(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> NoiseResponse:
        return await self._noise.fetch_noise(lat, lon, location_name=location_name)

    async def get_stations(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> list[EnvironmentalStation]:
        aq, noise = await asyncio.gather(
            self.get_air_quality(lat, lon, location_name=location_name),
            self.get_noise(lat, lon, location_name=location_name),
        )
        return [*aq.stations, *noise.stations]

    async def get_analytics(
        self, lat: float, lon: float, *, location_name: str | None = None
    ) -> EnvironmentAnalyticsResponse:
        # Strict failure isolation: gather with return_exceptions=True so one provider outage never breaks others.
        now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        results = await asyncio.gather(
            self.get_air_quality(lat, lon, location_name=location_name),
            self.get_weather(lat, lon, location_name=location_name),
            self.get_temperature(lat, lon, location_name=location_name),
            self.get_noise(lat, lon, location_name=location_name),
            return_exceptions=True,
        )

        aq = (
            results[0]
            if isinstance(results[0], AirQualityResponse)
            else AirQualityResponse(
                available=False, location_name=location_name, lat=lat, lon=lon,
                provider="Open-Meteo Air Quality (CAMS)", attribution=OPEN_METEO_ATTRIBUTION,
                provenance="unavailable", freshness="unavailable", retrieved_at=now_iso,
                error=str(results[0]),
            )
        )
        weather = (
            results[1]
            if isinstance(results[1], WeatherResponse)
            else WeatherResponse(
                available=False, location_name=location_name, lat=lat, lon=lon,
                provider="Open-Meteo Weather", attribution=OPEN_METEO_ATTRIBUTION,
                provenance="unavailable", freshness="unavailable", retrieved_at=now_iso,
                error=str(results[1]),
            )
        )
        temp = (
            results[2]
            if isinstance(results[2], TemperatureHeatResponse)
            else TemperatureHeatResponse(
                available=False, location_name=location_name, lat=lat, lon=lon,
                provider="Open-Meteo Grid (NWP)", attribution=OPEN_METEO_ATTRIBUTION,
                provenance="unavailable", freshness="unavailable", retrieved_at=now_iso,
                error=str(results[2]),
            )
        )
        noise = (
            results[3]
            if isinstance(results[3], NoiseResponse)
            else NoiseResponse(
                available=False, location_name=location_name, lat=lat, lon=lon,
                retrieved_at=now_iso, error=str(results[3]),
            )
        )

        summary_obs: list[EnvironmentalObservation] = []
        summary_obs.extend(aq.pollutants)
        summary_obs.extend(weather.current)
        if temp.surface_temperature_c:
            summary_obs.append(temp.surface_temperature_c)

        unavailable_domains: list[str] = []
        if not aq.available:
            unavailable_domains.append("air_quality")
        if not weather.available:
            unavailable_domains.append("weather")
        if not temp.available:
            unavailable_domains.append("temperature_heat")
        if not noise.available:
            unavailable_domains.append("noise")

        all_stations = [*aq.stations, *noise.stations]
        physical_count = sum(
            1 for s in all_stations if s.station_type in ("air_quality_station", "noise_sensor")
        )
        model_count = sum(
            1 for s in all_stations if s.station_type in ("air_quality_model", "weather_grid")
        )

        return EnvironmentAnalyticsResponse(
            location_name=location_name,
            lat=lat,
            lon=lon,
            retrieved_at=now_iso,
            air_quality=aq,
            weather=weather,
            temperature=temp,
            noise=noise,
            summary_observations=summary_obs,
            station_count=len(all_stations),
            physical_station_count=physical_count,
            model_grid_count=model_count,
            unavailable_domains=unavailable_domains,
        )
