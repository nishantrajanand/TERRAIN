"""Pydantic schemas for Step 5: Environmental Intelligence & Monitoring."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProvenanceType = Literal[
    "verified",
    "source_reported",
    "derived",
    "estimated",
    "simulated",
    "unavailable",
]
FreshnessType = Literal["fresh", "stale", "forecast", "unavailable"]
ProviderAvailability = Literal["available", "unavailable", "key_unset", "degraded"]
QualityStatus = Literal["validated", "unvalidated", "modelled", "derived", "unavailable"]
CalibrationStatus = Literal[
    "calibrated",
    "uncalibrated",
    "unknown",
    "not_applicable_model",
    "unavailable",
]


class EnvironmentalObservation(BaseModel):
    parameter: str
    label: str
    value: float | None = None
    unit: str
    lat: float
    lon: float
    observation_time: str | None = None
    retrieved_at: str
    provider: str
    source_id: str | None = None
    provenance: ProvenanceType
    freshness: FreshnessType
    is_forecast: bool = False
    quality_note: str | None = None
    resolution_km: float | None = None
    quality_status: QualityStatus = "modelled"
    calibration_status: CalibrationStatus = "not_applicable_model"
    source_fields: dict[str, Any] = Field(default_factory=dict)


class EnvironmentalStation(BaseModel):
    id: str
    name: str
    station_type: Literal["air_quality_model", "air_quality_station", "weather_grid", "noise_sensor"]
    lat: float
    lon: float
    provider: str
    provenance: ProvenanceType
    freshness: FreshnessType
    observation_time: str | None = None
    retrieved_at: str | None = None
    primary_parameter: str | None = None
    primary_value: float | None = None
    primary_unit: str | None = None
    quality_status: QualityStatus = "modelled"
    calibration_status: CalibrationStatus = "not_applicable_model"
    measurements: list[EnvironmentalObservation] = Field(default_factory=list)
    attribution: str
    source_fields: dict[str, Any] = Field(default_factory=dict)


class AirQualitySeriesPoint(BaseModel):
    timestamp: str
    is_forecast: bool = False
    pm2_5: float | None = None
    pm10: float | None = None
    nitrogen_dioxide: float | None = None
    sulphur_dioxide: float | None = None
    carbon_monoxide: float | None = None
    ozone: float | None = None


class AirQualityResponse(BaseModel):
    available: bool
    location_name: str | None = None
    lat: float
    lon: float
    provider: str
    attribution: str
    provenance: ProvenanceType
    freshness: FreshnessType
    observation_time: str | None = None
    retrieved_at: str
    cached: bool = False
    us_aqi: float | None = None
    us_aqi_category: str | None = None
    european_aqi: float | None = None
    european_aqi_note: str = (
        "EEA European AQI uses a separate scale from US EPA AQI; do not apply US EPA categories to European AQI."
    )
    aqi_standard_note: str = "US EPA AQI (0-500) & EEA European AQI provided by Open-Meteo/CAMS model (ESTIMATED)."
    pollutants: list[EnvironmentalObservation] = Field(default_factory=list)
    stations: list[EnvironmentalStation] = Field(default_factory=list)
    history: list[AirQualitySeriesPoint] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class WeatherHourlyPoint(BaseModel):
    timestamp: str
    is_forecast: bool = False
    temperature_2m_c: float | None = None
    surface_temperature_0cm_c: float | None = None
    relative_humidity_pct: float | None = None
    precipitation_mm: float | None = None
    wind_speed_kph: float | None = None
    wind_direction_deg: float | None = None
    cloud_cover_pct: float | None = None


class WeatherResponse(BaseModel):
    available: bool
    location_name: str | None = None
    lat: float
    lon: float
    timezone: str | None = None
    provider: str
    attribution: str
    provenance: ProvenanceType
    freshness: FreshnessType
    observation_time: str | None = None
    retrieved_at: str
    cached: bool = False
    current: list[EnvironmentalObservation] = Field(default_factory=list)
    hourly: list[WeatherHourlyPoint] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class HeatGridCell(BaseModel):
    id: str
    lat: float
    lon: float
    half_size_deg: float
    air_temp_c: float | None = None
    surface_temp_0cm_c: float | None = None
    wind_speed_kph: float | None = None
    wind_direction_deg: float | None = None
    precipitation_mm: float | None = None
    relative_humidity_pct: float | None = None
    resolution_km: float
    provenance: ProvenanceType = "estimated"
    freshness: FreshnessType = "fresh"


class TemperatureHeatResponse(BaseModel):
    available: bool
    location_name: str | None = None
    lat: float
    lon: float
    provider: str
    attribution: str
    provenance: ProvenanceType
    freshness: FreshnessType
    observation_time: str | None = None
    retrieved_at: str
    cached: bool = False
    air_temperature_c: EnvironmentalObservation | None = None
    surface_temperature_c: EnvironmentalObservation | None = None
    grid_resolution_km: float | None = None
    grid_cells: list[HeatGridCell] = Field(default_factory=list)
    min_air_temp_c: float | None = None
    max_air_temp_c: float | None = None
    note: str = (
        "Air temperature at 2 m and soil temperature at 0 cm are kept strictly separate. "
        "Satellite land-surface temperature (LST) is UNAVAILABLE (no satellite LST dataset configured). "
        "Grid cells are ESTIMATED regional NWP model outputs — not physical sensors or building-level temperatures."
    )
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class NoiseResponse(BaseModel):
    available: bool = False
    location_name: str | None = None
    lat: float
    lon: float
    provider: str = "None (no calibrated dB feed configured)"
    provenance: ProvenanceType = "unavailable"
    freshness: FreshnessType = "unavailable"
    retrieved_at: str
    stations: list[EnvironmentalStation] = Field(default_factory=list)
    note: str = (
        "Calibrated decibel (dB) noise measurements are UNAVAILABLE for this location. "
        "TERRAIN never fabricates dB readings from traffic or passes 311 noise complaints off as measured sound levels."
    )
    error: str | None = None


class EnvironmentalProviderMeta(BaseModel):
    id: str
    name: str
    domain: Literal["weather", "air_quality", "temperature_heat", "noise"]
    endpoint: str
    key_required: bool
    status: ProviderAvailability
    default_provenance: ProvenanceType
    license_note: str
    coverage_note: str
    attribution: str
    rate_limit_note: str = ""
    non_commercial_only: bool = False


class EnvironmentStatusResponse(BaseModel):
    module: str = "environment"
    providers: list[EnvironmentalProviderMeta] = Field(default_factory=list)
    approved_ai_tools: list[str] = Field(default_factory=list)


class EnvironmentAnalyticsResponse(BaseModel):
    location_name: str | None = None
    lat: float
    lon: float
    retrieved_at: str
    air_quality: AirQualityResponse
    weather: WeatherResponse
    temperature: TemperatureHeatResponse
    noise: NoiseResponse
    summary_observations: list[EnvironmentalObservation] = Field(default_factory=list)
    station_count: int = 0
    physical_station_count: int = 0
    model_grid_count: int = 0
    unavailable_domains: list[str] = Field(default_factory=list)


class EnvironmentAIQueryRequest(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=600)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    location_name: str | None = None
    use_ollama: bool = True


class EnvironmentAIQueryResponse(BaseModel):
    tool_called: str
    used_ollama: bool = False
    summary: str
    provenance: ProvenanceType
    tool_result: dict[str, Any] = Field(default_factory=dict)
