"""Normalized Pydantic schemas for Step 3 Building Intelligence."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.geography import BuildingFeature, VectorFeature

ConfidenceStatus = Literal["VERIFIED", "DERIVED", "ESTIMATED", "UNAVAILABLE"]

BuildingClassification = Literal[
    "residential",
    "commercial",
    "industrial",
    "institutional",
    "educational",
    "healthcare",
    "government",
    "mixed_use",
    "other",
    "unknown",
]

IdentifierScheme = Literal[
    "osm",
    "overture_gers",
    "provider_feature",
    "openfreemap_tile",
    "session_temporary",
]

RelationshipType = Literal["directly_connected", "nearby", "unavailable"]


class PropertyProvenance(BaseModel):
    value: Any = None
    unit: str | None = None
    source: str = "Unavailable"
    status: ConfidenceStatus = "UNAVAILABLE"
    note: str | None = None


class SourceIdentifier(BaseModel):
    scheme: IdentifierScheme
    value: str
    label: str
    stable: bool = True


class InfrastructureRelation(BaseModel):
    id: str
    osm_id: int | None = None
    layer: Literal["roads", "railways", "bridges", "tunnels", "water", "parks", "facilities"]
    category: str | None = None
    name: str | None = None
    distance_m: float
    relationship: RelationshipType
    relationship_reason: str
    source: str
    center: tuple[float, float] = Field(description="[lon, lat]")


class BuildingIntelligenceRecord(BaseModel):
    building_id: str
    id_scheme: IdentifierScheme
    id_is_stable: bool
    name: str | None = None
    address: str | None = None
    coordinates: tuple[float, float] = Field(description="[lon, lat]")
    building_type: str | None = None
    building_subtype: str | None = None
    classification: BuildingClassification = "unknown"
    classification_inferred: bool = False
    classification_evidence: str | None = None
    height_m: float | None = None
    floors: int | None = None
    min_height_m: float | None = None
    ground_elevation_m: float | None = None
    footprint_area_m2: float | None = None
    roof_shape: str | None = None
    roof_material: str | None = None
    roof_colour: str | None = None
    provider: str
    source_attribution: str
    source_identifiers: list[SourceIdentifier] = Field(default_factory=list)
    provenance: dict[str, PropertyProvenance] = Field(default_factory=dict)
    raw_tags: dict[str, Any] = Field(default_factory=dict)
    nearby_infrastructure: list[InfrastructureRelation] = Field(default_factory=list)
    data_availability_summary: str
    last_updated_at: datetime | None = None


class BuildingProvenanceResponse(BaseModel):
    building_id: str
    id_is_stable: bool
    provider: str
    source_attribution: str
    source_identifiers: list[SourceIdentifier] = Field(default_factory=list)
    provenance: dict[str, PropertyProvenance] = Field(default_factory=dict)
    raw_tags: dict[str, Any] = Field(default_factory=dict)
    cached: bool = False


class BuildingInspectRequest(BaseModel):
    provider: str = "OpenStreetMap"
    attribution: str = "© OpenStreetMap contributors"
    building_id: str | None = None
    osm_id: int | None = None
    name: str | None = None
    coordinates: tuple[float, float] = Field(description="[lon, lat]")
    polygon: list[tuple[float, float]] | None = None
    height_m: float | None = None
    height_source: str | None = None
    height_quality: str | None = None
    levels: int | None = None
    levels_quality: str | None = None
    address: str | None = None
    building_type: str | None = None
    roof_info: dict[str, Any] = Field(default_factory=dict)
    raw_tags: dict[str, Any] = Field(default_factory=dict)
    infrastructure_context: list[VectorFeature] = Field(default_factory=list)
    max_radius_m: float = Field(default=250.0, ge=10.0, le=2000.0)
    limit_per_layer: int = Field(default=4, ge=1, le=10)


class NearbyInfrastructureRequest(BaseModel):
    building_id: str | None = None
    coordinates: tuple[float, float] = Field(description="[lon, lat]")
    polygon: list[tuple[float, float]] | None = None
    features: list[VectorFeature] = Field(default_factory=list)
    max_radius_m: float = Field(default=250.0, ge=10.0, le=2000.0)
    limit_per_layer: int = Field(default=4, ge=1, le=10)


class NearbyInfrastructureResponse(BaseModel):
    coordinates: tuple[float, float]
    max_radius_m: float
    total_found: int
    relations: list[InfrastructureRelation] = Field(default_factory=list)
    cached: bool = False
    note: str = "Proximity alone does not confirm physical road or utility connection."


class BuildingSearchRequest(BaseModel):
    query: str = Field(default="", max_length=160)
    classification: BuildingClassification | None = None
    provider: str = "OpenFreeMap Global 3D"
    buildings: list[BuildingFeature] = Field(default_factory=list)
    limit: int = Field(default=25, ge=1, le=100)


class BuildingSearchResult(BaseModel):
    building_id: str
    id_is_stable: bool
    id_scheme: IdentifierScheme
    name: str | None = None
    classification: BuildingClassification
    coordinates: tuple[float, float]
    height_m: float | None = None
    height_status: ConfidenceStatus
    match_reason: str
    provider: str


class BuildingSearchResponse(BaseModel):
    query: str
    classification: BuildingClassification | None = None
    scope: Literal["loaded_area", "postgis"]
    indexed_count: int
    total_matches: int
    results: list[BuildingSearchResult] = Field(default_factory=list)
    message: str
