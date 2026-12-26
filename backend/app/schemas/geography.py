"""Pydantic schemas for geocoding, persisted locations, providers, buildings, and infrastructure."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

LayerId = Literal[
    "imagery",
    "terrain",
    "buildings",
    "roads",
    "railways",
    "bridges",
    "tunnels",
    "parks",
    "water",
    "facilities",
]
DataQuality = Literal["real", "estimated", "simulated"]
HeightSource = Literal["osm_height", "osm_levels_estimated", "default_estimated"]
DataOrigin = Literal["live", "cache", "stale_cache", "database"]
DatabaseSyncStatus = Literal["saved", "not_configured", "unavailable", "error", "skipped"]


class BoundingBox(BaseModel):
    south: float = Field(ge=-90.0, le=90.0)
    west: float = Field(ge=-180.0, le=180.0)
    north: float = Field(ge=-90.0, le=90.0)
    east: float = Field(ge=-180.0, le=180.0)

    @model_validator(mode="after")
    def validate_order(self) -> BoundingBox:
        if self.north <= self.south:
            raise ValueError("Bounding box 'north' must be greater than 'south'.")
        if self.east <= self.west:
            raise ValueError("Bounding box 'east' must be greater than 'west'.")
        return self

    def area_km2(self) -> float:
        mid_lat_rad = math.radians((self.south + self.north) / 2.0)
        height_km = (self.north - self.south) * 111.32
        width_km = (self.east - self.west) * 111.32 * max(0.01, abs(math.cos(mid_lat_rad)))
        return round(height_km * width_km, 3)

    def rounded_key(self, decimals: int = 3) -> str:
        return (
            f"{round(self.south, decimals)},{round(self.west, decimals)},"
            f"{round(self.north, decimals)},{round(self.east, decimals)}"
        )


class CameraState(BaseModel):
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    height_m: float = Field(gt=5.0, le=50_000_000.0)
    heading_deg: float = 0.0
    pitch_deg: float = -45.0
    roll_deg: float = 0.0


class LocationResult(BaseModel):
    id: str
    name: str
    display_name: str
    place_type: str = "place"
    region: str | None = None
    country: str | None = None
    country_code: str | None = None
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    bbox: BoundingBox | None = None
    importance: float | None = None
    source: str
    attribution: str


class GeocodeResponse(BaseModel):
    query: str
    provider: str
    cached: bool = False
    ambiguous: bool = False
    results: list[LocationResult] = Field(default_factory=list)
    message: str
    attribution: str


class ActiveLocationState(BaseModel):
    location: LocationResult | None = None
    camera: CameraState | None = None
    selected_at: datetime | None = None
    recent_locations: list[LocationResult] = Field(default_factory=list)


class SaveLocationRequest(BaseModel):
    location: LocationResult
    camera: CameraState | None = None


class BuildingFeature(BaseModel):
    id: str
    osm_id: int
    name: str | None = None
    category: str = "unknown"
    building_type: str | None = None
    address: str | None = None
    polygon: list[tuple[float, float]] = Field(description="Closed outer ring of [lon, lat] coordinates")
    center: tuple[float, float] = Field(description="[lon, lat] centroid")
    height_m: float
    height_source: HeightSource
    height_quality: DataQuality
    levels: int | None = None
    levels_quality: DataQuality | None = None
    roof_info: dict[str, Any] = Field(default_factory=dict)
    source: str = "OpenStreetMap Overpass API"
    attribution: str = "© OpenStreetMap contributors"
    last_fetched_at: datetime | None = None
    tags: dict[str, Any] = Field(default_factory=dict)


class VectorFeature(BaseModel):
    id: str
    osm_id: int
    osm_type: Literal["way", "node", "relation"] = "way"
    layer: Literal["roads", "railways", "bridges", "tunnels", "parks", "water", "facilities"]
    category: str | None = None
    geometry_type: Literal["Point", "LineString", "Polygon"]
    coordinates: list[tuple[float, float]]
    name: str | None = None
    feature_class: str | None = None
    surface: str | None = None
    lanes: int | None = None
    maxspeed: str | None = None
    oneway: str | None = None
    is_bridge: bool = False
    is_tunnel: bool = False
    railway_usage: str | None = None
    electrified: str | None = None
    quality: DataQuality = "real"
    source: str = "OpenStreetMap Overpass API"
    attribution: str = "© OpenStreetMap contributors"
    last_fetched_at: datetime | None = None
    tags: dict[str, Any] = Field(default_factory=dict)


class GeographyLayerMeta(BaseModel):
    id: LayerId
    label: str
    available: bool
    feature_count: int = 0
    quality: DataQuality = "real"
    source: str
    attribution: str
    note: str | None = None


class DatabaseSyncSummary(BaseModel):
    status: DatabaseSyncStatus = "skipped"
    persisted: bool = False
    buildings_inserted: int = 0
    buildings_updated: int = 0
    infrastructure_inserted: int = 0
    infrastructure_updated: int = 0
    message: str = "Database persistence not requested."


class AreaDataRequest(BaseModel):
    bbox: BoundingBox
    max_features: int = Field(default=3200, ge=50, le=5000)
    force_refresh: bool = False
    persist_to_db: bool = True


class AreaDataResponse(BaseModel):
    bbox: BoundingBox
    area_km2: float
    provider: str
    provider_endpoint: str | None = None
    data_origin: DataOrigin = "live"
    cached: bool = False
    truncated: bool = False
    last_fetched_at: datetime | None = None
    buildings: list[BuildingFeature] = Field(default_factory=list)
    roads: list[VectorFeature] = Field(default_factory=list)
    railways: list[VectorFeature] = Field(default_factory=list)
    bridges: list[VectorFeature] = Field(default_factory=list)
    tunnels: list[VectorFeature] = Field(default_factory=list)
    parks: list[VectorFeature] = Field(default_factory=list)
    water: list[VectorFeature] = Field(default_factory=list)
    facilities: list[VectorFeature] = Field(default_factory=list)
    layers: list[GeographyLayerMeta] = Field(default_factory=list)
    building_category_counts: dict[str, int] = Field(default_factory=dict)
    infrastructure_category_counts: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    database_sync: DatabaseSyncSummary | None = None
    attribution: str = "© OpenStreetMap contributors"


class ProviderConfigResponse(BaseModel):
    default_crs_epsg: int
    geocoding: dict[str, Any]
    imagery: dict[str, Any]
    terrain: dict[str, Any]
    vector_data: dict[str, Any]
    google_3d_tiles: dict[str, Any]
    default_layer_visibility: dict[LayerId, bool]
    offline_cache_enabled: bool
    cache_ttl_seconds: int


class BuildingListResponse(BaseModel):
    items: list[BuildingFeature] = Field(default_factory=list)
    total: int = 0
    limit: int
    offset: int
    database_connected: bool
    message: str


class InfrastructureListResponse(BaseModel):
    items: list[VectorFeature] = Field(default_factory=list)
    total: int = 0
    limit: int
    offset: int
    database_connected: bool
    message: str


class GeographySummaryResponse(BaseModel):
    database_connected: bool
    total_buildings: int = 0
    total_infrastructure: int = 0
    building_categories: dict[str, int] = Field(default_factory=dict)
    infrastructure_layers: dict[str, int] = Field(default_factory=dict)
    infrastructure_categories: dict[str, int] = Field(default_factory=dict)
    real_height_buildings: int = 0
    estimated_height_buildings: int = 0
    last_synced_at: datetime | None = None
    synced_regions_count: int = 0
    message: str
