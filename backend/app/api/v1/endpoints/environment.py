"""FastAPI endpoints for Step 5: Environmental Intelligence & Monitoring."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.core.config import Settings, get_settings
from app.environment.ai_tools import answer_environment_query
from app.environment.service import EnvironmentService
from app.schemas.environment import (
    AirQualityResponse,
    EnvironmentAIQueryRequest,
    EnvironmentAIQueryResponse,
    EnvironmentAnalyticsResponse,
    EnvironmentalObservation,
    EnvironmentalProviderMeta,
    EnvironmentalStation,
    EnvironmentStatusResponse,
    NoiseResponse,
    TemperatureHeatResponse,
    WeatherResponse,
)

router = APIRouter(prefix="/environment", tags=["Environment"])


def get_environment_service(settings: Settings = Depends(get_settings)) -> EnvironmentService:
    return EnvironmentService(settings=settings)


@router.get("/status", response_model=EnvironmentStatusResponse, summary="Environmental module & provider status")
async def read_environment_status(
    service: EnvironmentService = Depends(get_environment_service),
) -> EnvironmentStatusResponse:
    return service.get_status()


@router.get("/providers", response_model=list[EnvironmentalProviderMeta], summary="List environmental providers")
async def read_environment_providers(
    service: EnvironmentService = Depends(get_environment_service),
) -> list[EnvironmentalProviderMeta]:
    return service.get_providers()


@router.get("/air-quality", response_model=AirQualityResponse, summary="Air quality pollutants & stations")
async def read_air_quality(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> AirQualityResponse:
    return await service.get_air_quality(lat, lon, location_name=location_name)


@router.get("/weather", response_model=WeatherResponse, summary="Current weather, history & forecast")
async def read_weather(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> WeatherResponse:
    return await service.get_weather(lat, lon, location_name=location_name)


@router.get("/temperature", response_model=TemperatureHeatResponse, summary="Air temperature & urban heat grid")
async def read_temperature(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> TemperatureHeatResponse:
    return await service.get_temperature(lat, lon, location_name=location_name)


@router.get("/noise", response_model=NoiseResponse, summary="Calibrated dB noise stations (honest state)")
async def read_noise(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> NoiseResponse:
    return await service.get_noise(lat, lon, location_name=location_name)


@router.get("/stations", response_model=list[EnvironmentalStation], summary="All environmental stations/nodes")
async def read_stations(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> list[EnvironmentalStation]:
    return await service.get_stations(lat, lon, location_name=location_name)


@router.get("/observations", response_model=list[EnvironmentalObservation], summary="Flat environmental observations")
async def read_observations(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> list[EnvironmentalObservation]:
    analytics = await service.get_analytics(lat, lon, location_name=location_name)
    return analytics.summary_observations


@router.get("/history", response_model=dict, summary="Historical AQ & weather time series")
async def read_history(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> dict:
    analytics = await service.get_analytics(lat, lon, location_name=location_name)
    prov = (
        "estimated"
        if analytics.air_quality.available or analytics.weather.available
        else "unavailable"
    )
    return {
        "location_name": location_name,
        "lat": lat,
        "lon": lon,
        "air_quality_history": [p.model_dump() for p in analytics.air_quality.history],
        "weather_hourly": [p.model_dump() for p in analytics.weather.hourly],
        "provenance": prov,
    }


@router.get("/analytics", response_model=EnvironmentAnalyticsResponse, summary="Aggregated environmental analytics")
async def read_analytics(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    location_name: str | None = Query(default=None, max_length=120),
    service: EnvironmentService = Depends(get_environment_service),
) -> EnvironmentAnalyticsResponse:
    return await service.get_analytics(lat, lon, location_name=location_name)


@router.post("/ai/query", response_model=EnvironmentAIQueryResponse, summary="Grounded local AI environmental query")
async def query_environment_ai(
    payload: EnvironmentAIQueryRequest,
    service: EnvironmentService = Depends(get_environment_service),
    settings: Settings = Depends(get_settings),
) -> EnvironmentAIQueryResponse:
    return await answer_environment_query(
        service,
        settings,
        prompt=payload.prompt,
        lat=payload.lat,
        lon=payload.lon,
        location_name=payload.location_name,
        use_ollama=payload.use_ollama,
    )
