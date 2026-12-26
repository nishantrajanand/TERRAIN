"""Pydantic schemas for Step 6.1: Disaster Simulation Foundation & Scenario Engine."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

DisasterType = Literal["FLOOD", "FIRE", "EARTHQUAKE", "EVACUATION"]
ScenarioLifecycleStatus = Literal[
    "draft",
    "configured",
    "validated",
    "running",
    "paused",
    "completed",
    "stopped",
    "error",
]
DisasterProvenanceType = Literal[
    "verified",
    "derived",
    "estimated",
    "simulated",
    "unavailable",
]


def bbox_area_km2(south: float, west: float, north: float, east: float) -> float:
    """Compute approximate rectangular bounding-box area in km² using mean latitude."""
    lat_km = abs(north - south) * 111.32
    mean_lat_rad = math.radians((north + south) * 0.5)
    lon_km = abs(east - west) * 111.32 * max(0.01, math.cos(mean_lat_rad))
    return round(lat_km * lon_km, 4)


class GeoBoundingBox(BaseModel):
    south: float = Field(..., ge=-90.0, le=90.0, description="Southern latitude in degrees (WGS84)")
    west: float = Field(..., ge=-180.0, le=180.0, description="Western longitude in degrees (WGS84)")
    north: float = Field(..., ge=-90.0, le=90.0, description="Northern latitude in degrees (WGS84)")
    east: float = Field(..., ge=-180.0, le=180.0, description="Eastern longitude in degrees (WGS84)")

    @model_validator(mode="after")
    def validate_bounds(self) -> "GeoBoundingBox":
        if self.north <= self.south:
            raise ValueError("Bounding box 'north' must be greater than 'south'.")
        if self.east <= self.west:
            raise ValueError("Bounding box 'east' must be greater than 'west'.")
        return self

    @property
    def center(self) -> tuple[float, float]:
        return (
            round((self.south + self.north) * 0.5, 6),
            round((self.west + self.east) * 0.5, 6),
        )

    @property
    def area_km2(self) -> float:
        return bbox_area_km2(self.south, self.west, self.north, self.east)


class DisasterResourceLimits(BaseModel):
    max_duration_s: float = Field(..., description="Maximum simulation duration (seconds)")
    max_area_km2: float = Field(..., description="Maximum geographic bounding-box area (km²)")
    max_objects: int = Field(..., description="Maximum simulated objects per scenario")
    max_concurrent_scenarios: int = Field(..., description="Maximum concurrently running scenarios")
    max_event_history: int = Field(..., description="Maximum retained events per scenario")
    max_update_hz: float = Field(..., description="Maximum simulation update frequency (Hz)")
    min_time_step_s: float = Field(..., description="Minimum allowed fixed time step (seconds)")
    max_time_step_s: float = Field(..., description="Maximum allowed fixed time step (seconds)")
    execution_mode: Literal["cpu_first"] = "cpu_first"


class DisasterInputDataRef(BaseModel):
    input_id: str
    dataset: str
    label: str
    source: str
    available: bool
    provenance: DisasterProvenanceType
    unit: str
    timestamp: str | None = None
    note: str = ""


class DisasterScenarioConfig(BaseModel):
    time_step_s: float = Field(default=10.0, gt=0.0, description="Fixed simulation time step (seconds)")
    max_duration_s: float = Field(default=3600.0, gt=0.0, description="Maximum simulation duration (seconds)")
    random_seed: int = Field(default=42, ge=0, le=2_147_483_647, description="Deterministic PRNG seed")
    max_objects: int = Field(default=500, ge=1, description="Configured object cap for future domain engine")
    target_update_hz: float = Field(default=1.0, gt=0.0, description="Target playback update frequency (Hz)")
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Placeholder metadata parameters for Steps 6.2-6.5 (no physics executed in Step 6.1)",
    )


class DisasterEvent(BaseModel):
    seq: int
    event_type: str
    sim_time_s: float
    timestamp: str
    message: str
    provenance: DisasterProvenanceType = "simulated"
    details: dict[str, Any] = Field(default_factory=dict)


class DisasterScenarioCreateRequest(BaseModel):
    scenario_type: DisasterType
    name: str = Field(..., min_length=2, max_length=120)
    location_name: str = Field(..., min_length=1, max_length=120)
    location_id: str | None = Field(default=None, max_length=160)
    bbox: GeoBoundingBox
    config_version: str = Field(default="1.0", max_length=32)
    config: DisasterScenarioConfig = Field(default_factory=DisasterScenarioConfig)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class DisasterScenarioUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    bbox: GeoBoundingBox | None = None
    config: DisasterScenarioConfig | None = None
    assumptions: list[str] | None = None
    limitations: list[str] | None = None


class DisasterScenarioTypeMeta(BaseModel):
    scenario_type: DisasterType
    label: str
    framework_only: bool = True
    planned_step: str
    model_version: str
    description: str
    required_inputs: list[str]
    supported_units: dict[str, str]
    assumptions: list[str]
    limitations: list[str]


class DisasterValidationResult(BaseModel):
    scenario_id: str
    valid: bool
    status: ScenarioLifecycleStatus
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    resource_usage: dict[str, Any] = Field(default_factory=dict)
    input_refs: list[DisasterInputDataRef] = Field(default_factory=list)


class DisasterScenarioRecord(BaseModel):
    scenario_id: str
    scenario_type: DisasterType
    name: str
    location_name: str
    location_id: str | None = None
    center_lat: float
    center_lon: float
    bbox: GeoBoundingBox
    area_km2: float
    config_version: str
    model_version: str
    framework_only: bool = True
    status: ScenarioLifecycleStatus
    config: DisasterScenarioConfig
    input_refs: list[DisasterInputDataRef] = Field(default_factory=list)
    provenance: DisasterProvenanceType = "unavailable"
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    sim_time_s: float = 0.0
    step_count: int = 0
    rng_state_digest: str = ""
    active_objects: int = 0
    event_count: int = 0
    created_at: str
    updated_at: str
    last_error: str | None = None


class DisasterScenarioStateResponse(BaseModel):
    scenario_id: str
    scenario_type: DisasterType
    name: str
    location_name: str
    status: ScenarioLifecycleStatus
    framework_only: bool = True
    model_version: str
    sim_time_s: float
    time_step_s: float
    max_duration_s: float
    progress_pct: float
    step_count: int
    random_seed: int
    rng_state_digest: str
    active_objects: int = 0
    provenance: DisasterProvenanceType = "unavailable"
    input_refs: list[DisasterInputDataRef] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    hazard_outputs: dict[str, Any] = Field(
        default_factory=dict,
        description="Empty in Step 6.1 — no fabricated flood, fire, earthquake, or evacuation outputs.",
    )
    updated_at: str


class DisasterStatusResponse(BaseModel):
    module: str = "disaster"
    stage: str = "Step 6.1 — Scenario Foundation"
    framework_only: bool = True
    scenario_count: int
    running_scenario_count: int
    supported_types: list[DisasterType]
    resource_limits: DisasterResourceLimits
    approved_ai_tools: list[str]


class DisasterAIQueryRequest(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=600)
    scenario_id: str | None = None
    use_ollama: bool = True


class DisasterAIQueryResponse(BaseModel):
    tool_called: str
    used_ollama: bool = False
    summary: str
    provenance: DisasterProvenanceType
    tool_result: dict[str, Any] = Field(default_factory=dict)
