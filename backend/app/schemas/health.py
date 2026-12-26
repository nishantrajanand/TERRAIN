"""Health and diagnostics schemas."""

from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import ComponentState


class DatabaseHealth(BaseModel):
    status: ComponentState
    configured: bool
    connected: bool
    target: str | None = None
    postgis_available: bool = False
    postgis_version: str | None = None
    message: str


class OllamaHealthSummary(BaseModel):
    status: ComponentState
    enabled: bool
    reachable: bool
    base_url: str
    selected_model: str
    model_available: bool
    message: str


class GeographyConfigSummary(BaseModel):
    default_crs_epsg: int
    tile_source_configured: bool
    tile_source_type: str
    osm_attribution: str


class HealthResponse(BaseModel):
    status: ComponentState
    app_name: str
    version: str
    environment: str
    timestamp: datetime
    database: DatabaseHealth
    ollama: OllamaHealthSummary
    geography: GeographyConfigSummary
