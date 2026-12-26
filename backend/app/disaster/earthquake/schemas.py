"""Pydantic schemas for Step 6.4: Earthquake Impact & Vulnerability Screening.

Clearly distinguishes relative dimensionless shaking screening indices (0–100) from
validated GMPE outputs, physical ground motion (PGA/PGV/MMI), or structural engineering models.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

EARTHQUAKE_MODEL_VERSION = "eq-shaking-screening-0.4.0"
EARTHQUAKE_MODEL_DISCLAIMER = (
    "Earthquake scenario screening based on configured assumptions and available "
    "geographic data. Not a validated seismic hazard forecast or structural safety assessment."
)

EarthquakeModelStatus = Literal[
    "READY",
    "RUNNING",
    "PAUSED",
    "COMPLETED",
    "STOPPED",
    "ERROR",
    "DATA UNAVAILABLE",
]
EarthquakeProvenance = Literal[
    "VERIFIED",
    "DERIVED",
    "ESTIMATED",
    "USER_DEFINED",
    "SIMULATED",
    "UNAVAILABLE",
]
AttenuationProfile = Literal["standard", "rapid", "gradual", "custom"]
ShakingCategory = Literal["none", "low", "moderate", "high", "very_high"]
VulnerabilityIndicator = Literal[
    "INSUFFICIENT_DATA",
    "UNKNOWN",
    "LOW_INDICATOR",
    "MODERATE_INDICATOR",
    "ELEVATED_INDICATOR",
]


class ShakingLegendItem(BaseModel):
    category: ShakingCategory
    label: str
    min_index: float
    max_index: float | None
    color: str


SHAKING_LEGEND: tuple[ShakingLegendItem, ...] = (
    ShakingLegendItem(category="low", label="Low", min_index=15.0, max_index=35.0, color="#fde68a"),
    ShakingLegendItem(category="moderate", label="Moderate", min_index=35.0, max_index=60.0, color="#fdba74"),
    ShakingLegendItem(category="high", label="High", min_index=60.0, max_index=80.0, color="#f97316"),
    ShakingLegendItem(category="very_high", label="Very High", min_index=80.0, max_index=100.0, color="#b91c1c"),
)


class EarthquakeScenarioConfig(BaseModel):
    epicentre_lat: float | None = Field(default=None, ge=-90.0, le=90.0, description="Epicentre latitude (WGS84)")
    epicentre_lon: float | None = Field(default=None, ge=-180.0, le=180.0, description="Epicentre longitude (WGS84)")
    magnitude_mw: float = Field(default=5.8, ge=2.0, le=9.0, description="Scenario moment magnitude (Mw)")
    focal_depth_km: float = Field(default=12.0, ge=1.0, le=300.0, description="Scenario focal depth (km)")
    analysis_radius_km: float = Field(default=5.0, ge=0.5, le=50.0, description="Bounded analysis radius (km)")
    attenuation_profile: AttenuationProfile = "standard"
    attenuation_slope: float = Field(
        default=1.5,
        ge=0.5,
        le=4.0,
        description="Distance-decay exponent used when attenuation_profile='custom'",
    )
    site_amplification_factor: float = Field(
        default=1.0,
        ge=0.5,
        le=2.5,
        description="USER_DEFINED relative site amplification multiplier (1.0 = neutral)",
    )
    reference_pga_g: float | None = Field(
        default=None,
        gt=0.0,
        le=3.0,
        description="Optional USER_DEFINED reference PGA (g) at epicentre; NEVER inferred from Mw",
    )
    wave_sweep_km_per_s: float = Field(
        default=0.35,
        ge=0.05,
        le=8.0,
        description="Illustrative uniform sweep speed (km/s) for stepping visualization only (NOT real seismic wave speed)",
    )
    grid_resolution_m: float = Field(default=180.0, ge=50.0, le=1000.0, description="Target spatial grid spacing (m)")
    max_cells: int = Field(default=1600, ge=100, le=5000, description="Bounded grid cell cap (<= disaster_max_objects)")
    time_step_s: float = Field(default=5.0, ge=1.0, le=300.0, description="Fixed simulation time step (s)")
    max_duration_s: float = Field(default=60.0, ge=5.0, le=3600.0, description="Maximum scenario duration (s)")
    random_seed: int = Field(default=42, ge=0, le=2_147_483_647)

    @model_validator(mode="after")
    def validate_pair_and_step(self) -> "EarthquakeScenarioConfig":
        if (self.epicentre_lat is None) != (self.epicentre_lon is None):
            raise ValueError("Provide both epicentre_lat and epicentre_lon, or leave both empty.")
        if self.time_step_s > self.max_duration_s:
            raise ValueError("time_step_s cannot exceed max_duration_s.")
        return self


class EarthquakeBuildingInput(BaseModel):
    id: str = Field(..., max_length=120)
    name: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=80)
    building_type: str | None = Field(default=None, max_length=80)
    center_lat: float = Field(..., ge=-90.0, le=90.0)
    center_lon: float = Field(..., ge=-180.0, le=180.0)
    height_m: float | None = Field(default=None, ge=0.0, le=1500.0)
    height_source: str | None = Field(default=None, max_length=60)
    levels: int | None = Field(default=None, ge=0, le=300)
    tags: dict[str, Any] = Field(default_factory=dict)


class EarthquakeInfraInput(BaseModel):
    id: str = Field(..., max_length=120)
    name: str | None = Field(default=None, max_length=160)
    layer: Literal["roads", "bridges", "railways", "facilities", "other"] = "other"
    category: str | None = Field(default=None, max_length=80)
    center_lat: float = Field(..., ge=-90.0, le=90.0)
    center_lon: float = Field(..., ge=-180.0, le=180.0)


TRUST_BOUNDARY_NOTE = (
    "Client-reported loaded/eligible/duplicate totals describe frontend preprocessing and "
    "cannot be independently verified by the backend. Server-verified counts apply strictly "
    "to the payload actually received — NOT the full city or original viewport inventory."
)


def _check_non_negative_int(value: int, name: str) -> None:
    if value < 0:
        raise ValueError(f"{name} must be a non-negative integer.")


class EarthquakeLayerCoverage(BaseModel):
    """Coverage metadata separating client-reported preprocessing from server-verified counts.

    Strict validation rejects negative counts, coverage_pct outside [0, 100], and
    impossible metadata combinations without silently clamping invalid values.
    """

    # --- A. Client-reported preprocessing metadata (NOT independently verified by server) ---
    client_reported_loaded: int | None = Field(default=None, ge=0)
    client_reported_eligible_in_radius: int | None = Field(default=None, ge=0)
    client_reported_duplicates_removed: int | None = Field(default=None, ge=0)
    client_reported_missing_ids: int | None = Field(default=None, ge=0)
    client_selection_method: str | None = Field(default=None, min_length=1, max_length=120)
    client_metadata_supplied: bool = False

    # --- B. Server-verified metadata (computed strictly from actual received payload) ---
    submitted_count: int = Field(default=0, ge=0)
    server_duplicates_removed: int = Field(default=0, ge=0)
    server_unique_count: int = Field(default=0, ge=0)
    server_missing_ids: int = Field(default=0, ge=0)
    server_in_radius_count: int = Field(default=0, ge=0)
    server_outside_radius_count: int = Field(default=0, ge=0)
    server_analyzed_count: int = Field(default=0, ge=0)
    server_unanalyzed_count: int = Field(default=0, ge=0)
    server_returned_count: int = Field(default=0, ge=0)

    # --- C. Legacy / summary fields (maintained strictly without mixing FE+BE duplicates) ---
    loaded: int = Field(default=0, ge=0)
    deduplicated: int = Field(default=0, ge=0)
    duplicates_removed: int = Field(default=0, ge=0)
    missing_ids: int = Field(default=0, ge=0)
    eligible_in_radius: int = Field(default=0, ge=0)
    submitted: int = Field(default=0, ge=0)
    analyzed: int = Field(default=0, ge=0)
    omitted: int = Field(default=0, ge=0)
    coverage_pct: float = Field(default=100.0, ge=0.0, le=100.0)
    truncated: bool = False
    selection_method: str = Field(default="complete", min_length=1, max_length=120)
    trust_boundary_note: str = TRUST_BOUNDARY_NOTE

    @model_validator(mode="after")
    def validate_coverage_consistency(self) -> "EarthquakeLayerCoverage":
        if self.duplicates_removed > self.loaded:
            raise ValueError("duplicates_removed cannot exceed loaded.")
        if self.deduplicated > self.loaded:
            raise ValueError("deduplicated cannot exceed loaded.")
        if self.deduplicated > 0 and self.eligible_in_radius > self.deduplicated:
            raise ValueError("eligible_in_radius cannot exceed deduplicated.")
        if self.eligible_in_radius > self.loaded:
            raise ValueError("eligible_in_radius cannot exceed loaded.")
        if self.omitted > self.eligible_in_radius:
            raise ValueError("omitted cannot exceed eligible_in_radius.")
        if self.deduplicated + self.duplicates_removed > self.loaded:
            raise ValueError("deduplicated + duplicates_removed cannot exceed loaded.")
        if self.server_duplicates_removed > self.submitted_count:
            raise ValueError("server_duplicates_removed cannot exceed submitted_count.")
        if self.server_unique_count > self.submitted_count:
            raise ValueError("server_unique_count cannot exceed submitted_count.")
        if self.server_analyzed_count > self.server_in_radius_count:
            raise ValueError("server_analyzed_count cannot exceed server_in_radius_count.")
        if (
            self.client_reported_duplicates_removed is not None
            and self.client_reported_loaded is not None
            and self.client_reported_duplicates_removed > self.client_reported_loaded
        ):
            raise ValueError("client_reported_duplicates_removed cannot exceed client_reported_loaded.")
        if (
            self.client_reported_eligible_in_radius is not None
            and self.client_reported_loaded is not None
            and self.client_reported_eligible_in_radius > self.client_reported_loaded
        ):
            raise ValueError("client_reported_eligible_in_radius cannot exceed client_reported_loaded.")
        return self


def build_layer_coverage(
    *,
    submitted_count: int,
    server_duplicates_removed: int,
    server_missing_ids: int,
    server_in_radius_count: int,
    server_outside_radius_count: int,
    server_analyzed_count: int,
    server_returned_count: int,
    client_cov: EarthquakeLayerCoverage | None,
) -> EarthquakeLayerCoverage:
    """Reconcile client-reported preprocessing metadata with server-verified payload counts.

    Exact server definitions (never overridden by client metadata):
      server_unique_count = submitted_count - server_duplicates_removed
      server_unanalyzed_count = server_in_radius_count - server_analyzed_count

    Backend-removed duplicates are NEVER counted as spatially omitted features and
    client duplicate counts are NEVER summed with backend duplicate counts.
    """
    server_unique_count = max(0, submitted_count - server_duplicates_removed)
    server_unanalyzed_count = max(0, server_in_radius_count - server_analyzed_count)

    if client_cov is not None:
        cr_loaded = (
            client_cov.client_reported_loaded
            if client_cov.client_reported_loaded is not None
            else client_cov.loaded
        )
        cr_elig = (
            client_cov.client_reported_eligible_in_radius
            if client_cov.client_reported_eligible_in_radius is not None
            else client_cov.eligible_in_radius
        )
        cr_dup = (
            client_cov.client_reported_duplicates_removed
            if client_cov.client_reported_duplicates_removed is not None
            else client_cov.duplicates_removed
        )
        cr_miss = (
            client_cov.client_reported_missing_ids
            if client_cov.client_reported_missing_ids is not None
            else client_cov.missing_ids
        )
        cr_method = (
            client_cov.client_selection_method
            if client_cov.client_selection_method is not None
            else client_cov.selection_method
        )

        # Features claimed eligible by client that were NOT even submitted (spatial sampling gap).
        # Backend-removed duplicates are strictly inside `submitted_count`, so they are NOT counted here.
        client_sampling_omitted = max(0, cr_elig - submitted_count)
        effective_eligible = server_in_radius_count + client_sampling_omitted
        omitted = client_sampling_omitted + server_unanalyzed_count

        # Keep summary loaded/deduplicated/dup aligned with client preprocessing metadata
        # (never adding server_duplicates_removed to client_reported_duplicates_removed).
        sum_loaded = max(cr_loaded, submitted_count)
        sum_dup = cr_dup if cr_loaded >= submitted_count else server_duplicates_removed
        sum_dedup = max(0, sum_loaded - sum_dup)
        sum_elig = max(effective_eligible, server_in_radius_count)
        # Ensure validator invariant sum_elig <= sum_dedup <= sum_loaded
        if sum_elig > sum_dedup:
            sum_dedup = min(sum_loaded, sum_elig)
            if sum_elig > sum_loaded:
                sum_loaded = sum_elig
                sum_dedup = sum_elig
            sum_dup = max(0, sum_loaded - sum_dedup)
        cov_pct = (
            round((server_analyzed_count / effective_eligible) * 100.0, 1)
            if effective_eligible > 0
            else 100.0
        )
        truncated = omitted > 0
        if truncated:
            method = cr_method if cr_method and cr_method != "complete" else "client_reported_subset"
        else:
            method = "complete"

        return EarthquakeLayerCoverage(
            client_reported_loaded=cr_loaded,
            client_reported_eligible_in_radius=cr_elig,
            client_reported_duplicates_removed=cr_dup,
            client_reported_missing_ids=cr_miss,
            client_selection_method=cr_method,
            client_metadata_supplied=True,
            submitted_count=submitted_count,
            server_duplicates_removed=server_duplicates_removed,
            server_unique_count=server_unique_count,
            server_missing_ids=server_missing_ids,
            server_in_radius_count=server_in_radius_count,
            server_outside_radius_count=server_outside_radius_count,
            server_analyzed_count=server_analyzed_count,
            server_unanalyzed_count=server_unanalyzed_count,
            server_returned_count=server_returned_count,
            loaded=sum_loaded,
            deduplicated=sum_dedup,
            duplicates_removed=sum_dup,
            missing_ids=cr_miss,
            eligible_in_radius=effective_eligible,
            submitted=submitted_count,
            analyzed=server_analyzed_count,
            omitted=omitted,
            coverage_pct=min(100.0, max(0.0, cov_pct)),
            truncated=truncated,
            selection_method=method,
            trust_boundary_note=TRUST_BOUNDARY_NOTE,
        )

    cov_pct = (
        round((server_analyzed_count / server_in_radius_count) * 100.0, 1)
        if server_in_radius_count > 0
        else 100.0
    )
    return EarthquakeLayerCoverage(
        client_reported_loaded=None,
        client_reported_eligible_in_radius=None,
        client_reported_duplicates_removed=None,
        client_reported_missing_ids=None,
        client_selection_method=None,
        client_metadata_supplied=False,
        submitted_count=submitted_count,
        server_duplicates_removed=server_duplicates_removed,
        server_unique_count=server_unique_count,
        server_missing_ids=server_missing_ids,
        server_in_radius_count=server_in_radius_count,
        server_outside_radius_count=server_outside_radius_count,
        server_analyzed_count=server_analyzed_count,
        server_unanalyzed_count=server_unanalyzed_count,
        server_returned_count=server_returned_count,
        loaded=submitted_count,
        deduplicated=server_unique_count,
        duplicates_removed=server_duplicates_removed,
        missing_ids=server_missing_ids,
        eligible_in_radius=server_in_radius_count,
        submitted=submitted_count,
        analyzed=server_analyzed_count,
        omitted=server_unanalyzed_count,
        coverage_pct=min(100.0, max(0.0, cov_pct)),
        truncated=server_unanalyzed_count > 0,
        selection_method="complete" if server_unanalyzed_count == 0 else "server_subset",
        trust_boundary_note=TRUST_BOUNDARY_NOTE,
    )


class EarthquakePrepareRequest(BaseModel):
    buildings: list[EarthquakeBuildingInput] = Field(default_factory=list, max_length=2500)
    infrastructure: list[EarthquakeInfraInput] = Field(default_factory=list, max_length=2500)
    building_coverage: EarthquakeLayerCoverage | None = None
    infrastructure_coverage: dict[str, EarthquakeLayerCoverage] = Field(default_factory=dict)


class EarthquakeEventItem(BaseModel):
    seq: int
    sim_time_s: float
    event_type: str
    message: str
    provenance: EarthquakeProvenance = "SIMULATED"


class EarthquakeGridMeta(BaseModel):
    rows: int
    cols: int
    total_cells: int
    cells_within_radius: int
    cell_height_m: float
    cell_width_m: float
    cell_area_m2: float
    grid_footprint_km2: float
    analysis_radius_km: float
    attenuation_exponent: float
    attenuation_profile: AttenuationProfile


class EarthquakeShakingCell(BaseModel):
    row: int
    col: int
    south: float
    west: float
    north: float
    east: float
    epicentral_distance_km: float
    hypocentral_distance_km: float
    shaking_index: float  # Dimensionless relative index 0-100 (NOT MMI, PGA, PGV, or Sa)
    category: ShakingCategory
    assumed_pga_g: float | None = None  # Populated ONLY when user explicitly supplies reference_pga_g
    wave_reached: bool = True


class EarthquakeDistanceRing(BaseModel):
    radius_km: float
    label: str
    epicentre_lat: float
    epicentre_lon: float


class EarthquakeBuildingItem(BaseModel):
    building_id: str
    name: str | None = None
    category: str | None = None
    epicentral_distance_km: float
    shaking_index: float
    shaking_category: ShakingCategory
    assumed_pga_g: float | None = None
    vulnerability_indicator: VulnerabilityIndicator
    material_tag: str | None = None
    material_provenance: EarthquakeProvenance = "UNAVAILABLE"
    construction_year: str | None = None
    year_provenance: EarthquakeProvenance = "UNAVAILABLE"
    height_m: float | None = None
    height_provenance: EarthquakeProvenance = "UNAVAILABLE"
    levels: int | None = None
    levels_provenance: EarthquakeProvenance = "UNAVAILABLE"
    data_completeness: Literal["partial", "insufficient"] = "insufficient"
    note: str = (
        "Indicator only — does NOT predict collapse, damage grade, casualties, "
        "or structural safety."
    )


class EarthquakeInfraItem(BaseModel):
    infra_id: str
    name: str | None = None
    layer: str
    category: str | None = None
    epicentral_distance_km: float
    shaking_index: float
    shaking_category: ShakingCategory
    assumed_pga_g: float | None = None
    provenance: EarthquakeProvenance = "ESTIMATED"
    note: str = "Proximity & shaking-zone screening only — does NOT indicate failure or closure."


class EarthquakeStateResponse(BaseModel):
    scenario_id: str
    model_status: EarthquakeModelStatus
    model_version: str = EARTHQUAKE_MODEL_VERSION
    epicentre_lat: float
    epicentre_lon: float
    magnitude_mw: float
    focal_depth_km: float
    analysis_radius_km: float
    attenuation_profile: AttenuationProfile
    attenuation_exponent: float
    site_amplification_factor: float
    reference_pga_g: float | None = None
    sim_time_s: float
    max_duration_s: float
    time_step_s: float
    step_count: int
    progress_pct: float
    wave_sweep_radius_km: float
    peak_shaking_index: float = 0.0
    exposed_cells: int = 0
    exposed_buildings_count: int = 0
    total_buildings_checked: int = 0
    unknown_vulnerability_count: int = 0
    insufficient_data_count: int = 0
    unknown_vulnerability_only_count: int = 0
    confirmed_indicator_count: int = 0
    buildings_truncated: bool = False
    buildings_coverage_pct: float = 100.0
    building_duplicates_removed: int = 0
    building_client_duplicates_removed: int | None = None
    exposed_infrastructure_count: int = 0
    total_infrastructure_checked: int = 0
    infrastructure_truncated: bool = False
    infra_duplicates_removed: int = 0
    infra_client_duplicates_removed: int | None = None
    geological_data_status: Literal["DATA UNAVAILABLE"] = "DATA UNAVAILABLE"
    provenance: EarthquakeProvenance = "UNAVAILABLE"
    disclaimer: str = EARTHQUAKE_MODEL_DISCLAIMER
    updated_at: str


class EarthquakeShakingResponse(BaseModel):
    scenario_id: str
    unit: Literal["relative_index_0_100"] = "relative_index_0_100"
    is_validated_gmpe: bool = False
    is_physical_mmi: bool = False
    is_observed_pga: bool = False
    reference_pga_user_defined: bool = False
    epicentre_lat: float
    epicentre_lon: float
    wave_sweep_radius_km: float
    peak_index: float = 0.0
    exposed_cells: int = 0
    returned_cells: int = 0
    truncated: bool = False
    cells: list[EarthquakeShakingCell] = Field(default_factory=list)
    rings: list[EarthquakeDistanceRing] = Field(default_factory=list)
    legend: list[ShakingLegendItem] = Field(default_factory=lambda: list(SHAKING_LEGEND))
    provenance: EarthquakeProvenance = "ESTIMATED"
    note: str = (
        "Configurable relative distance-decay screening index (0–100) — NOT a validated "
        "GMPE, MMI, PGA, PGV, or spectral acceleration forecast."
    )


class EarthquakeBuildingsResponse(BaseModel):
    scenario_id: str
    total_checked: int
    exposed_count: int
    unknown_or_insufficient_count: int
    insufficient_data_count: int = 0
    unknown_count: int = 0
    confirmed_indicator_count: int = 0
    unavailable_attributes_count: int = 0
    duplicates_removed: int = 0
    server_duplicates_removed: int = 0
    client_reported_duplicates_removed: int | None = None
    missing_ids_count: int = 0
    server_missing_ids_count: int = 0
    server_unique_count: int = 0
    server_in_radius_count: int = 0
    server_outside_radius_count: int = 0
    server_unanalyzed_count: int = 0
    coverage: EarthquakeLayerCoverage | None = None
    trust_boundary_note: str = TRUST_BOUNDARY_NOTE
    by_category: dict[str, int] = Field(default_factory=dict)
    by_vulnerability: dict[str, int] = Field(default_factory=dict)
    returned_count: int
    items: list[EarthquakeBuildingItem] = Field(default_factory=list)
    limitation: str = (
        "Centroid-based proximity screening. Missing structural attributes yield "
        "INSUFFICIENT_DATA/UNKNOWN — never inferred as safe or unsafe."
    )
    disclaimer: str = EARTHQUAKE_MODEL_DISCLAIMER


class EarthquakeInfrastructureResponse(BaseModel):
    scenario_id: str
    total_checked: int
    exposed_count: int
    duplicates_removed: int = 0
    server_duplicates_removed: int = 0
    client_reported_duplicates_removed: int | None = None
    missing_ids_count: int = 0
    server_missing_ids_count: int = 0
    server_unique_count: int = 0
    server_in_radius_count: int = 0
    server_outside_radius_count: int = 0
    server_unanalyzed_count: int = 0
    truncated: bool = False
    layer_coverage: dict[str, EarthquakeLayerCoverage] = Field(default_factory=dict)
    trust_boundary_note: str = TRUST_BOUNDARY_NOTE
    by_layer: dict[str, int] = Field(default_factory=dict)
    by_category: dict[str, int] = Field(default_factory=dict)
    returned_count: int
    items: list[EarthquakeInfraItem] = Field(default_factory=list)
    limitation: str = (
        "Point/midpoint proximity screening only — does NOT indicate bridge failure, "
        "road closure, or utility outage."
    )
    disclaimer: str = EARTHQUAKE_MODEL_DISCLAIMER


class EarthquakeDiagnosticsResponse(BaseModel):
    scenario_id: str
    model_version: str = EARTHQUAKE_MODEL_VERSION
    model_status: EarthquakeModelStatus
    config: EarthquakeScenarioConfig
    grid: EarthquakeGridMeta | None = None
    computation_ms: float = 0.0
    geological_data_status: Literal["DATA UNAVAILABLE"] = "DATA UNAVAILABLE"
    missing_inputs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    events: list[EarthquakeEventItem] = Field(default_factory=list)
    disclaimer: str = EARTHQUAKE_MODEL_DISCLAIMER
    updated_at: str


class EarthquakeProvenanceEntry(BaseModel):
    field: str
    source: str
    provenance: EarthquakeProvenance
    note: str


class EarthquakeProvenanceResponse(BaseModel):
    scenario_id: str
    model_version: str = EARTHQUAKE_MODEL_VERSION
    is_validated_gmpe: bool = False
    entries: list[EarthquakeProvenanceEntry] = Field(default_factory=list)
    disclaimer: str = EARTHQUAKE_MODEL_DISCLAIMER
