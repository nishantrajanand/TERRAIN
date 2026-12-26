"""Pydantic v2 schemas for Step 6.2 Flood & Water Inundation Screening."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.disaster import DisasterProvenanceType

FloodType = Literal["PLUVIAL", "WATER_LEVEL"]
FloodRainfallSourceType = Literal["open_meteo_observed", "open_meteo_forecast", "user_defined", "unavailable"]
FloodModelStatus = Literal["READY", "RUNNING", "PAUSED", "COMPLETED", "ERROR", "DATA UNAVAILABLE"]
DepthCategory = Literal["none", "shallow", "moderate", "significant", "deep"]
ExposureCategory = Literal["none", "low", "moderate", "high"]

FLOOD_MODEL_VERSION = "flood-d8-screening-0.2.0"
FLOOD_MODEL_DISCLAIMER = (
    "Terrain-based flood screening. Not a validated hydrodynamic flood forecast."
)

FLOOD_DEPTH_LEGEND: list[dict[str, Any]] = [
    {"category": "shallow", "label": "Shallow", "min_m": 0.05, "max_m": 0.15, "color": "#bae6fd"},
    {"category": "moderate", "label": "Moderate", "min_m": 0.15, "max_m": 0.50, "color": "#38bdf8"},
    {"category": "significant", "label": "Significant", "min_m": 0.50, "max_m": 1.50, "color": "#0284c7"},
    {"category": "deep", "label": "Deep", "min_m": 1.50, "max_m": None, "color": "#1e3a8a"},
]


class FloodRainfallInput(BaseModel):
    intensity_mm_hr: float = Field(..., ge=0.0, le=500.0, description="Rainfall intensity (mm/hour)")
    duration_min: float = Field(..., ge=0.0, le=1440.0, description="Rainfall duration (minutes)")
    source_type: FloodRainfallSourceType = "user_defined"
    source_label: str = "User-defined hypothetical scenario assumption"
    timestamp: str | None = None
    is_forecast: bool = False
    provenance: DisasterProvenanceType = "estimated"


class FloodScenarioConfig(BaseModel):
    flood_type: FloodType = "PLUVIAL"
    rainfall_intensity_mm_hr: float = Field(default=35.0, ge=0.0, le=500.0, description="Rainfall intensity in mm/hour")
    rainfall_duration_min: float = Field(default=60.0, ge=0.0, le=1440.0, description="Rainfall duration in minutes")
    use_live_rainfall: bool = Field(
        default=False,
        description="If true, fetch Open-Meteo precipitation (labeled forecast/estimated accordingly).",
    )
    water_level_m: float | None = Field(
        default=None,
        ge=-100.0,
        le=9000.0,
        description="Water-surface elevation in metres above approximate MSL (EGM96) for WATER_LEVEL mode.",
    )
    water_level_datum: str = "Approximate MSL (AWS Terrarium / EGM96 vertical reference)"
    water_level_source: str = "USER_DEFINED hypothetical water level"
    initial_water_depth_m: float = Field(default=0.0, ge=0.0, le=20.0, description="Initial uniform surface water depth (m)")
    infiltration_mm_hr: float = Field(default=5.0, ge=0.0, le=200.0, description="Simplified constant infiltration loss (mm/hour)")
    grid_resolution_m: float = Field(default=65.0, ge=25.0, le=250.0, description="Target terrain grid cell size (m)")
    max_cells: int = Field(default=3600, ge=100, le=10000, description="Maximum computation grid cells")
    time_step_s: float = Field(default=60.0, ge=1.0, le=300.0, description="Fixed simulation time step (s)")
    max_duration_s: float = Field(default=3600.0, ge=10.0, le=86400.0, description="Maximum simulation duration (s)")
    random_seed: int = Field(default=42, ge=0, le=2_147_483_647)
    config_version: str = "1.0"

    @model_validator(mode="after")
    def validate_flood_rules(self) -> "FloodScenarioConfig":
        if self.time_step_s > self.max_duration_s:
            raise ValueError("time_step_s cannot exceed max_duration_s.")
        if self.flood_type == "WATER_LEVEL" and self.water_level_m is None:
            raise ValueError("water_level_m is required when flood_type is WATER_LEVEL.")
        return self


class FloodTerrainDiagnostics(BaseModel):
    provider: str = "AWS Terrain Tiles (Terrarium PNG / SRTM, USGS, ASTER)"
    tile_zoom: int = 12
    native_resolution_m: float = Field(..., description="Source DEM native pixel resolution at scenario latitude (m/px)")
    source_dem_resolution_m: float = Field(..., description="Alias of native_resolution_m — never resampled grid spacing")
    grid_resolution_m: float = Field(..., description="Mean resampled terrain grid spacing (m)")
    grid_cell_height_m: float = Field(default=0.0, description="North-South cell height (m)")
    grid_cell_width_m: float = Field(default=0.0, description="East-West cell width at mean latitude (m)")
    cell_area_m2: float = Field(default=0.0, description="Exact latitude-adjusted single cell area (m²)")
    grid_representation: str = "cell_centered_grid"
    is_downsampled: bool = True
    bbox_area_km2: float = Field(default=0.0, description="Scenario bounding-box area (km²)")
    grid_footprint_km2: float = Field(default=0.0, description="Total terrain grid area rows*cols*cell_area (km²)")
    valid_terrain_area_km2: float = Field(default=0.0, description="Valid (non-NoData) terrain coverage area (km²)")
    rows: int
    cols: int
    total_cells: int
    valid_cells: int
    missing_cells: int
    coverage_pct: float
    min_elevation_m: float | None = None
    max_elevation_m: float | None = None
    pits_filled: int = 0
    flow_accumulation_unit: str = "contributing_cells (cell_count; multiply by cell_area_m2 for m²)"
    tiles_requested: int = 0
    tiles_loaded: int = 0
    tiles_failed: int = 0
    retrieved_at: str
    vertical_datum: str = "Approximate MSL (EGM96 / Terrarium)"
    provenance: DisasterProvenanceType = "estimated"
    warnings: list[str] = Field(default_factory=list)


class FloodExtentCell(BaseModel):
    row: int
    col: int
    south: float
    west: float
    north: float
    east: float
    elevation_m: float
    depth_m: float
    category: DepthCategory
    flow_accumulation: int = 0
    cell_count: int = 1  # terrain cells this rectangle stands for


class FloodFlowVector(BaseModel):
    lat: float
    lon: float
    to_lat: float
    to_lon: float
    slope_deg: float
    accumulation: int


class ExposureFeatureInput(BaseModel):
    id: str
    name: str | None = None
    category: str | None = None
    center_lat: float
    center_lon: float


class FloodExposureRequest(BaseModel):
    buildings: list[ExposureFeatureInput] = Field(default_factory=list, max_length=3000)
    roads: list[ExposureFeatureInput] = Field(default_factory=list, max_length=3000)


class BuildingExposureItem(BaseModel):
    building_id: str
    name: str | None = None
    classification: str | None = None
    exposed: bool
    exposure_category: ExposureCategory
    estimated_depth_m: float | None = None
    terrain_elevation_m: float | None = None
    note: str = "Centroid-to-cell screening estimate only (not full-footprint intersection or structural damage)."
    provenance: DisasterProvenanceType = "estimated"


class RoadExposureItem(BaseModel):
    road_id: str
    name: str | None = None
    road_class: str | None = None
    exposed: bool
    exposure_category: ExposureCategory
    estimated_depth_m: float | None = None
    terrain_elevation_m: float | None = None
    note: str = "Centroid-to-cell screening estimate only (not full-segment sweep or road closure)."
    provenance: DisasterProvenanceType = "estimated"


class FloodExposureSummary(BaseModel):
    scenario_id: str
    total_buildings_checked: int
    exposed_buildings_count: int
    buildings: list[BuildingExposureItem] = Field(default_factory=list)
    total_roads_checked: int
    exposed_roads_count: int
    roads: list[RoadExposureItem] = Field(default_factory=list)
    note: str = (
        "Exposure uses feature centroid-to-cell lookup (NOT full building polygon or road polyline intersection) "
        "against the same >= 0.05 m inundation threshold used by the flood model. "
        "Does not assert structural damage, collapse, or road closure."
    )
    provenance: DisasterProvenanceType = "estimated"


class FloodDiagnosticsResponse(BaseModel):
    scenario_id: str
    model_version: str = FLOOD_MODEL_VERSION
    disclaimer: str = FLOOD_MODEL_DISCLAIMER
    model_status: FloodModelStatus
    flood_type: FloodType
    terrain: FloodTerrainDiagnostics | None = None
    rainfall: FloodRainfallInput | None = None
    water_level_m: float | None = None
    water_level_source: str | None = None
    water_level_datum: str | None = None
    computation_ms: float = 0.0
    missing_inputs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class FloodWaterBalance(BaseModel):
    """Explicit mass-conservation ledger across all valid (non-NoData) terrain cells."""

    inundation_threshold_m: float = 0.05
    initial_volume_m3: float = 0.0
    cumulative_rainfall_depth_mm: float = 0.0
    rainfall_input_volume_m3: float = 0.0
    cumulative_infiltration_depth_mm: float = 0.0
    infiltration_loss_volume_m3: float = 0.0
    boundary_outflow_volume_m3: float = 0.0
    retained_total_volume_m3: float = 0.0
    inundated_volume_m3: float = 0.0
    sub_threshold_volume_m3: float = 0.0
    clamped_overflow_volume_m3: float = 0.0
    mass_balance_residual_m3: float = 0.0


class FloodStateResponse(BaseModel):
    scenario_id: str
    model_status: FloodModelStatus
    model_version: str = FLOOD_MODEL_VERSION
    disclaimer: str = FLOOD_MODEL_DISCLAIMER
    flood_type: FloodType
    sim_time_s: float
    max_duration_s: float
    time_step_s: float
    step_count: int
    progress_pct: float
    inundation_threshold_m: float = 0.05
    inundated_cells: int
    inundated_area_km2: float
    max_depth_m: float | None = None
    mean_depth_m: float | None = Field(
        default=None,
        description="Volume-exact mean depth over inundated cells (>= 0.05 m): inundated_volume_m3 / inundated_area_m2.",
    )
    mean_depth_valid_domain_m: float | None = Field(
        default=None,
        description="Mean depth across all valid (non-NoData) cells including dry and sub-threshold cells.",
    )
    total_volume_m3: float = Field(
        ...,
        description="Inundated water volume (>= 0.05 m) — reconciles exactly with inundated_area_km2 * mean_depth_m.",
    )
    total_domain_water_volume_m3: float = Field(
        default=0.0,
        description="All retained surface water across valid cells (including thin film 0 < d < 0.05 m).",
    )
    water_balance: FloodWaterBalance = Field(default_factory=FloodWaterBalance)
    terrain_coverage_pct: float
    missing_data_pct: float
    terrain_resolution_m: float | None = None
    rainfall: FloodRainfallInput | None = None
    water_level_m: float | None = None
    water_level_datum: str | None = None
    legend: list[dict[str, Any]] = Field(default_factory=lambda: list(FLOOD_DEPTH_LEGEND))
    provenance: DisasterProvenanceType = "simulated"
    updated_at: str


class FloodExtentResponse(BaseModel):
    scenario_id: str
    model_version: str = FLOOD_MODEL_VERSION
    truncated: bool = False
    total_inundated_cells: int
    returned_cells: int
    simplified: bool = False
    block_size: int = 1
    represented_cells: int = 0
    min_depth_m: float | None = None
    max_depth_m: float | None = None
    cells: list[FloodExtentCell] = Field(default_factory=list)
    legend: list[dict[str, Any]] = Field(default_factory=lambda: list(FLOOD_DEPTH_LEGEND))
    provenance: DisasterProvenanceType = "simulated"
    disclaimer: str = FLOOD_MODEL_DISCLAIMER


class FloodFlowResponse(BaseModel):
    scenario_id: str
    model_version: str = FLOOD_MODEL_VERSION
    returned_vectors: int
    vectors: list[FloodFlowVector] = Field(default_factory=list)
    provenance: DisasterProvenanceType = "derived"
    note: str = "Subsampled D8 steepest-descent surface flow directions derived from ~30–38 m Terrarium DEM."
