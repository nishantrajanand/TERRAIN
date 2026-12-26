"""Pydantic schemas for Step 6.3: Fire & Heat Propagation Intelligence.

All three modes (URBAN_FIRE, VEGETATION_FIRE, HEAT_EXPOSURE) remain distinct
engineering screening models with explicit provenance and physical units.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

FIRE_MODEL_VERSION = "fire-heat-screening-0.3.0"
FIRE_MODEL_DISCLAIMER = (
    "Scenario-based fire and heat screening. Not a validated fire-spread forecast "
    "or structural safety assessment."
)

FireScenarioMode = Literal["URBAN_FIRE", "VEGETATION_FIRE", "HEAT_EXPOSURE"]
FireModelStatus = Literal[
    "READY",
    "RUNNING",
    "PAUSED",
    "COMPLETED",
    "STOPPED",
    "ERROR",
    "DATA UNAVAILABLE",
]
FireProvenance = Literal[
    "VERIFIED",
    "DERIVED",
    "ESTIMATED",
    "USER_DEFINED",
    "SIMULATED",
    "UNAVAILABLE",
]
CellBurnState = Literal["UNBURNABLE", "UNBURNED", "BURNING", "BURNED", "NODATA"]
FuelClass = Literal[
    "vegetation_wooded",
    "vegetation_grass_park",
    "urban_assumed",
    "mixed_assumed",
    "non_fuel_water",
    "non_fuel_road",
    "non_fuel_barrier",
    "unknown",
    "unavailable",
]
HeatCategory = Literal["none", "low", "moderate", "high", "extreme"]


class FireHeatLegendItem(BaseModel):
    category: HeatCategory
    label: str
    min_index: float
    max_index: float | None
    color: str


FIRE_HEAT_LEGEND: tuple[FireHeatLegendItem, ...] = (
    FireHeatLegendItem(category="low", label="Low", min_index=15.0, max_index=35.0, color="#fde68a"),
    FireHeatLegendItem(category="moderate", label="Moderate", min_index=35.0, max_index=60.0, color="#fdba74"),
    FireHeatLegendItem(category="high", label="High", min_index=60.0, max_index=80.0, color="#f97316"),
    FireHeatLegendItem(category="extreme", label="Extreme", min_index=80.0, max_index=100.0, color="#dc2626"),
)


class FireIgnitionPoint(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0, description="Ignition latitude (WGS84 degrees)")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Ignition longitude (WGS84 degrees)")
    label: str = Field(default="Primary ignition", max_length=80)


class FireScenarioConfig(BaseModel):
    mode: FireScenarioMode = "URBAN_FIRE"
    ignition_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    ignition_lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    additional_ignitions: list[FireIgnitionPoint] = Field(default_factory=list, max_length=5)

    # Wind and environmental assumptions
    wind_speed_kmh: float = Field(default=12.0, ge=0.0, le=150.0, description="Wind speed (km/h)")
    wind_from_deg: float = Field(
        default=270.0,
        ge=0.0,
        le=360.0,
        description="Meteorological wind FROM direction (0=N, 90=E, 180=S, 270=W)",
    )
    use_live_weather: bool = Field(
        default=False,
        description="Fetch NWP wind/temp/RH from existing Step 5 Open-Meteo service (ESTIMATED, not station sensor)",
    )
    ambient_temp_c: float | None = Field(default=None, ge=-60.0, le=65.0, description="Air temperature 2 m (°C)")
    relative_humidity_pct: float | None = Field(default=None, ge=0.0, le=100.0, description="Relative humidity (%)")

    # Fuel & spread assumptions
    fuel_moisture_pct: float = Field(
        default=35.0,
        ge=5.0,
        le=100.0,
        description="USER_DEFINED fuel moisture screening assumption (%)",
    )
    assume_urban_fuel: bool = Field(
        default=True,
        description="Explicitly allow buildings/urban footprints as assumed fuel in URBAN_FIRE mode",
    )
    assume_vegetation_fuel: bool = Field(
        default=False,
        description="Explicitly treat unmapped non-barrier cells as assumed vegetation fuel when OSM polygons are absent",
    )
    roads_as_barriers: bool = Field(
        default=True,
        description="Treat wide arterial roads (motorway/trunk/primary/secondary) as non-fuel breaks in VEGETATION_FIRE mode",
    )
    default_fuel_load_factor: float = Field(
        default=0.70,
        ge=0.0,
        le=1.5,
        description="Dimensionless screening fuel availability multiplier (USER_DEFINED)",
    )
    base_spread_prob: float = Field(
        default=0.45,
        ge=0.0,
        le=1.0,
        description="Base per-60s neighbor ignition screening probability before wind/moisture/fuel modifiers",
    )
    burn_duration_s: float = Field(
        default=300.0,
        gt=0.0,
        le=7200.0,
        description="Time (s) a cell remains BURNING before transitioning to BURNED",
    )
    stochastic_variation: bool = Field(
        default=True,
        description="If true, use seeded PRNG for reproducible stochastic spread; if false, deterministic threshold",
    )

    # Heat exposure screening parameters (relative index 0-100, NOT kW/m² or °C)
    heat_decay_m: float = Field(default=120.0, ge=20.0, le=1000.0, description="Exponential decay length (m)")
    heat_wind_stretch: float = Field(default=0.35, ge=0.0, le=1.0, description="Downwind relative heat stretching factor")
    heat_exposure_radius_m: float = Field(default=420.0, ge=50.0, le=1500.0, description="Max heat screening radius (m)")

    # Grid & execution controls
    grid_resolution_m: float = Field(default=60.0, ge=25.0, le=250.0, description="Target cell spacing (m)")
    max_cells: int = Field(default=2500, ge=100, le=5000, description="Bounded cell cap (<= disaster_max_objects)")
    time_step_s: float = Field(default=60.0, ge=1.0, le=300.0, description="Fixed simulation time step (s)")
    max_duration_s: float = Field(default=1800.0, ge=10.0, le=86400.0, description="Maximum simulation duration (s)")
    random_seed: int = Field(default=42, ge=0, le=2_147_483_647)

    @model_validator(mode="after")
    def validate_pair_and_step(self) -> "FireScenarioConfig":
        if (self.ignition_lat is None) != (self.ignition_lon is None):
            raise ValueError("Provide both ignition_lat and ignition_lon, or leave both empty.")
        if self.time_step_s > self.max_duration_s:
            raise ValueError("time_step_s cannot exceed max_duration_s.")
        return self


class FirePolygonInput(BaseModel):
    id: str = Field(..., max_length=120)
    name: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    tags: dict[str, Any] = Field(default_factory=dict)
    # List of [lon, lat] vertices (GeoJSON order)
    coordinates: list[list[float]] = Field(..., min_length=3, max_length=500)


class FireLineInput(BaseModel):
    id: str = Field(..., max_length=120)
    name: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    # List of [lon, lat] vertices (GeoJSON order)
    coordinates: list[list[float]] = Field(..., min_length=2, max_length=300)


class FireFeaturePointInput(BaseModel):
    id: str = Field(..., max_length=120)
    name: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    center_lat: float = Field(..., ge=-90.0, le=90.0)
    center_lon: float = Field(..., ge=-180.0, le=180.0)
    tags: dict[str, Any] = Field(default_factory=dict)


class FirePrepareRequest(BaseModel):
    buildings: list[FireFeaturePointInput] = Field(default_factory=list, max_length=2500)
    roads: list[FireLineInput] = Field(default_factory=list, max_length=1500)
    vegetation_polygons: list[FirePolygonInput] = Field(default_factory=list, max_length=600)
    water_polygons: list[FirePolygonInput] = Field(default_factory=list, max_length=400)
    fetch_dem: bool = Field(
        default=False,
        description="Optionally sample AWS Terrarium z=12 elevation for mild slope adjustment (keeps NoData explicit)",
    )


class FireExposureRequest(BaseModel):
    buildings: list[FireFeaturePointInput] = Field(default_factory=list, max_length=2500)
    roads: list[FireFeaturePointInput] = Field(default_factory=list, max_length=1500)


class FireWindInput(BaseModel):
    wind_speed_kmh: float
    wind_from_deg: float
    wind_to_deg: float
    ambient_temp_c: float | None = None
    relative_humidity_pct: float | None = None
    source_type: Literal["open_meteo_current_nwp", "open_meteo_forecast", "user_defined", "unavailable"]
    source_label: str
    is_forecast: bool = False
    timestamp: str | None = None
    provenance: FireProvenance


class FireGridMeta(BaseModel):
    rows: int
    cols: int
    total_cells: int
    cell_height_m: float
    cell_width_m: float
    cell_area_m2: float
    bbox_area_km2: float
    grid_footprint_km2: float
    eligible_fuel_cells: int
    unburnable_cells: int
    nodata_cells: int
    unknown_fuel_cells: int
    vegetation_cells: int
    urban_assumed_cells: int
    water_barrier_cells: int
    road_barrier_cells: int
    fuel_counts: dict[str, int] = Field(default_factory=dict)
    dem_attached: bool = False
    dem_valid_cells: int = 0
    dem_source_resolution_m: float | None = None
    provenance_summary: dict[str, int] = Field(default_factory=dict)


class FireEventItem(BaseModel):
    seq: int
    sim_time_s: float
    event_type: str
    message: str
    provenance: FireProvenance = "SIMULATED"
    details: dict[str, Any] = Field(default_factory=dict)


class FireSpreadCell(BaseModel):
    row: int
    col: int
    south: float
    west: float
    north: float
    east: float
    state: CellBurnState
    fuel_class: FuelClass
    fuel_provenance: FireProvenance
    burn_elapsed_s: float = 0.0
    is_front: bool = False


class FireSpreadSeriesPoint(BaseModel):
    step: int
    sim_time_s: float
    burning_cells: int
    burned_cells: int
    new_burning_cells: int
    affected_area_km2: float
    burned_area_km2: float
    spread_direction_deg: float | None = None


class FireStateResponse(BaseModel):
    scenario_id: str
    mode: FireScenarioMode
    model_status: FireModelStatus
    model_version: str = FIRE_MODEL_VERSION
    sim_time_s: float
    max_duration_s: float
    time_step_s: float
    step_count: int
    progress_pct: float
    ignition_points: list[FireIgnitionPoint] = Field(default_factory=list)
    active_burning_cells: int = 0
    burned_cells: int = 0
    unburned_eligible_cells: int = 0
    unburnable_cells: int = 0
    nodata_cells: int = 0
    fire_front_cells: int = 0
    affected_area_km2: float = 0.0
    burned_area_km2: float = 0.0
    spread_direction_deg: float | None = None
    fuel_exhausted: bool = False
    wind: FireWindInput | None = None
    fuel_moisture_pct: float
    fuel_moisture_provenance: FireProvenance = "USER_DEFINED"
    heat_peak_index: float = 0.0
    heat_exposed_cells: int = 0
    provenance: FireProvenance = "UNAVAILABLE"
    disclaimer: str = FIRE_MODEL_DISCLAIMER
    updated_at: str


class FireSpreadResponse(BaseModel):
    scenario_id: str
    mode: FireScenarioMode
    model_status: FireModelStatus
    truncated: bool = False
    total_reported_cells: int = 0
    returned_cells: int = 0
    cells: list[FireSpreadCell] = Field(default_factory=list)
    front_cells: list[FireSpreadCell] = Field(default_factory=list)
    series: list[FireSpreadSeriesPoint] = Field(default_factory=list)
    spread_direction_deg: float | None = None
    wind_to_deg: float = 90.0
    wind_speed_kmh: float = 0.0
    provenance: FireProvenance = "SIMULATED"
    disclaimer: str = FIRE_MODEL_DISCLAIMER


class FireHeatCell(BaseModel):
    row: int
    col: int
    south: float
    west: float
    north: float
    east: float
    heat_index: float  # Relative dimensionless index 0-100 (NOT °C, NOT kW/m²)
    category: HeatCategory
    exposure_duration_s: float
    distance_to_fire_m: float


class FireHeatResponse(BaseModel):
    scenario_id: str
    mode: FireScenarioMode
    unit: Literal["relative_index_0_100"] = "relative_index_0_100"
    is_physical_temperature: bool = False
    is_radiative_flux_kw_m2: bool = False
    peak_index: float = 0.0
    mean_exposed_index: float = 0.0
    exposed_cells: int = 0
    returned_cells: int = 0
    truncated: bool = False
    cells: list[FireHeatCell] = Field(default_factory=list)
    legend: list[FireHeatLegendItem] = Field(default_factory=lambda: list(FIRE_HEAT_LEGEND))
    wind_stretch_applied: bool = False
    provenance: FireProvenance = "SIMULATED"
    note: str = (
        "Relative dimensionless heat screening index (0–100), NOT physical air/flame "
        "temperature (°C) and NOT radiative heat flux (kW/m²)."
    )


class FireBuildingExposureItem(BaseModel):
    building_id: str
    name: str | None = None
    classification: str | None = None
    exposed: bool
    in_fire_zone: bool = False
    exposure_category: HeatCategory = "none"
    relative_heat_index: float = 0.0
    distance_to_fire_m: float | None = None
    exposure_duration_s: float = 0.0
    note: str = (
        "Centroid-based proximity and relative-heat screening; does NOT predict "
        "ignition time, structural collapse, or safety."
    )
    provenance: FireProvenance = "SIMULATED"


class FireRoadExposureItem(BaseModel):
    road_id: str
    name: str | None = None
    road_class: str | None = None
    exposed: bool
    in_fire_zone: bool = False
    exposure_category: HeatCategory = "none"
    relative_heat_index: float = 0.0
    distance_to_fire_m: float | None = None
    exposure_duration_s: float = 0.0
    note: str = (
        "Road-midpoint proximity screening; does NOT sweep full road geometry or "
        "determine official road closures."
    )
    provenance: FireProvenance = "SIMULATED"


class FireExposureSummary(BaseModel):
    scenario_id: str
    mode: FireScenarioMode
    total_buildings_checked: int
    exposed_buildings_count: int
    in_fire_zone_buildings_count: int = 0
    buildings: list[FireBuildingExposureItem] = Field(default_factory=list)
    total_roads_checked: int
    exposed_roads_count: int
    in_fire_zone_roads_count: int = 0
    roads: list[FireRoadExposureItem] = Field(default_factory=list)
    exposed_vegetation_cells: int = 0
    geometry_limitation: str = (
        "Exposure uses building centroids and road midpoints against fire/heat grid cells — "
        "not full polygon/segment intersections or structural fire-resistance models."
    )
    provenance: FireProvenance = "SIMULATED"
    disclaimer: str = FIRE_MODEL_DISCLAIMER


class FireDiagnosticsResponse(BaseModel):
    scenario_id: str
    mode: FireScenarioMode
    model_version: str = FIRE_MODEL_VERSION
    model_status: FireModelStatus
    disclaimer: str = FIRE_MODEL_DISCLAIMER
    config: FireScenarioConfig
    grid: FireGridMeta | None = None
    wind: FireWindInput | None = None
    computation_ms: float = 0.0
    missing_inputs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    events: list[FireEventItem] = Field(default_factory=list)
    provenance_summary: dict[str, str] = Field(default_factory=dict)
    updated_at: str
