"""Strict Pydantic v2 contracts for Step 6.5.1: Evacuation Foundation.

Reuses the Step 6.3/6.4 uppercase provenance convention (including USER_DEFINED)
so all thresholds, manual zones, and manual closures remain explicitly distinguished
from derived, estimated, simulated, and unavailable data.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, model_validator, ConfigDict, PrivateAttr, StrictBool

EVACUATION_MODEL_VERSION = "evac-foundation-0.5.1"
EVACUATION_MODEL_DISCLAIMER = (
    "Evacuation road-hazard screening based on configured assumptions and available "
    "hazard screening data. Not an official emergency evacuation order, structural "
    "safety check, or guarantee of road passability or emergency access."
)

EvacuationProvenance = Literal[
    "VERIFIED",
    "DERIVED",
    "ESTIMATED",
    "USER_DEFINED",
    "SIMULATED",
    "UNAVAILABLE",
]
IncidentType = Literal["FLOOD", "FIRE", "EARTHQUAKE", "OTHER"]
RoadStatus = Literal[
    "PASSABLE_SCREENED",
    "EXPOSED_CAUTION",
    "HAZARD_IMPACTED",
    "MANUALLY_CLOSED",
    "HAZARD_DATA_UNAVAILABLE",
]
HazardCoverageState = Literal["FULL", "PARTIAL", "UNAVAILABLE"]


def _assert_finite(value: float, name: str) -> None:
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number.")


def _polygon_area_deg2(ring: list[list[float]]) -> float:
    n = len(ring)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        area += x1 * y2 - x2 * y1
    return abs(area) * 0.5


class ManualIncidentCircle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    center_lat: float = Field(..., ge=-90.0, le=90.0)
    center_lon: float = Field(..., ge=-180.0, le=180.0)
    radius_m: float = Field(..., gt=0.0, le=50_000.0)
    provenance: Literal["USER_DEFINED"] = "USER_DEFINED"

    @model_validator(mode="after")
    def check_finite(self) -> "ManualIncidentCircle":
        _assert_finite(self.center_lat, "center_lat")
        _assert_finite(self.center_lon, "center_lon")
        _assert_finite(self.radius_m, "radius_m")
        return self


class ManualIncidentPolygon(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Ring coordinates in GeoJSON order: [lon, lat]. Open or closed rings accepted.
    coordinates: list[list[float]] = Field(..., min_length=3, max_length=256)
    provenance: Literal["USER_DEFINED"] = "USER_DEFINED"

    @model_validator(mode="after")
    def validate_ring(self) -> "ManualIncidentPolygon":
        pts: list[list[float]] = []
        for idx, pt in enumerate(self.coordinates):
            if len(pt) != 2:
                raise ValueError(f"Polygon vertex {idx} must be [lon, lat].")
            lon, lat = pt[0], pt[1]
            _assert_finite(lon, f"coordinates[{idx}][0]")
            _assert_finite(lat, f"coordinates[{idx}][1]")
            if not (-180.0 <= lon <= 180.0) or not (-90.0 <= lat <= 90.0):
                raise ValueError(f"Polygon vertex {idx} ({lon}, {lat}) is outside WGS84 bounds.")
            pts.append([lon, lat])

        # Drop redundant closing vertex for uniqueness/area check if already closed.
        core = pts[:-1] if (len(pts) >= 4 and pts[0] == pts[-1]) else pts
        unique_pts = {(round(p[0], 9), round(p[1], 9)) for p in core}
        if len(unique_pts) < 3:
            raise ValueError("Polygon must contain at least 3 distinct non-closing vertices.")
        if _polygon_area_deg2(core) <= 1e-12:
            raise ValueError("Polygon area must be strictly positive (non-degenerate ring).")
        return self


class LinkedHazardRef(BaseModel):
    config_digest: str | None = None
    scenario_id: str = Field(..., min_length=3, max_length=120)
    scenario_type: Literal["FLOOD", "FIRE", "EARTHQUAKE"]
    location_name: str | None = None
    lifecycle_status: str | None = None
    model_version: str | None = None
    output_updated_at: str | None = None
    sim_time_s: float | None = Field(default=None, ge=0.0)
    grid_complete: bool = False
    usable: bool = False
    unavailable_reason: str | None = None


class IncidentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_type: IncidentType
    linked_scenario_id: str | None = Field(default=None, min_length=3, max_length=120)
    manual_circle: ManualIncidentCircle | None = None
    manual_polygon: ManualIncidentPolygon | None = None
    description: str = Field(default="", max_length=400)
    severity_label: str = Field(default="USER_DEFINED", max_length=60)
    provenance: Literal["USER_DEFINED"] = "USER_DEFINED"

    @model_validator(mode="after")
    def validate_incident(self) -> "IncidentConfig":
        has_manual = self.manual_circle is not None or self.manual_polygon is not None
        if self.manual_circle is not None and self.manual_polygon is not None:
            raise ValueError("Provide either manual_circle or manual_polygon, not both.")
        if self.incident_type == "OTHER":
            if self.linked_scenario_id is not None:
                raise ValueError("OTHER incidents cannot link to a hazard scenario_id.")
            if not has_manual:
                raise ValueError("OTHER incidents require manual_circle or manual_polygon geometry.")
        else:
            if not self.linked_scenario_id:
                raise ValueError(
                    f"{self.incident_type} incidents require linked_scenario_id pointing to an existing {self.incident_type} scenario."
                )
            if has_manual:
                raise ValueError(
                    f"{self.incident_type} incidents link to a hazard scenario and cannot also specify manual_circle/manual_polygon."
                )
        return self


class RoadHazardPolicy(BaseModel):
    """Configurable USER_DEFINED screening thresholds (never claimed as official safety standards)."""
    model_config = ConfigDict(extra="forbid")


    # Flood (m) — modeled depth at/above the impassable threshold closes the road by default.
    flood_caution_depth_m: float = Field(default=0.10, gt=0.0, le=20.0)
    flood_impassable_depth_m: float = Field(default=0.30, gt=0.0, le=20.0)
    flood_enable_impassable_closure: StrictBool = True
    flood_caution_delay_multiplier: float = Field(default=1.6, ge=1.0, le=20.0)

    # Fire — relative dimensionless 0-100 heat index (NOT °C or kW/m²).
    fire_close_on_active_cell: StrictBool = True
    fire_heat_caution_index: float = Field(default=35.0, ge=0.0, le=100.0)
    fire_heat_severe_index: float = Field(default=70.0, ge=0.0, le=100.0)
    fire_caution_delay_multiplier: float = Field(default=1.8, ge=1.0, le=20.0)
    fire_severe_delay_multiplier: float = Field(default=3.5, ge=1.0, le=30.0)

    # Earthquake — relative dimensionless 0-100 shaking index (NOT MMI/PGA/PGV).
    # Caution/delay ONLY by default; never infers bridge/road collapse.
    earthquake_shaking_caution_index: float = Field(default=60.0, ge=0.0, le=100.0)
    earthquake_caution_delay_multiplier: float = Field(default=1.5, ge=1.0, le=20.0)

    # Manual OTHER incident zone policy (never fabricates physical hazard metrics).
    manual_zone_status: Literal["EXPOSED_CAUTION", "HAZARD_IMPACTED"] = "HAZARD_IMPACTED"
    manual_zone_delay_multiplier: float = Field(default=2.5, ge=1.0, le=30.0)

    # Sampling & safety bounds
    max_sample_spacing_m: float | None = Field(default=None, gt=0.0, le=500.0)
    max_samples_per_edge: int = Field(default=150, ge=2, le=500)
    max_manual_closures: int = Field(default=500, ge=1, le=5000)

    # Derived from what the caller actually set; any submitted value is overwritten.
    provenance: Literal["SYSTEM_DEFAULT", "USER_DEFINED"] = "SYSTEM_DEFAULT"
    flood_closure_source: Literal["DEFAULT", "USER_DEFINED"] = "DEFAULT"
    setting_sources: dict[str, Literal["DEFAULT", "USER_DEFINED"]] = Field(default_factory=dict)

    # setting_sources as the caller sent it, before it is recomputed below.
    _submitted_sources: dict[str, str] | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def check_thresholds(self) -> "RoadHazardPolicy":
        for name in (
            "flood_caution_depth_m",
            "flood_impassable_depth_m",
            "flood_caution_delay_multiplier",
            "fire_heat_caution_index",
            "fire_heat_severe_index",
            "fire_caution_delay_multiplier",
            "fire_severe_delay_multiplier",
            "earthquake_shaking_caution_index",
            "earthquake_caution_delay_multiplier",
            "manual_zone_delay_multiplier",
        ):
            _assert_finite(getattr(self, name), name)
        if self.flood_impassable_depth_m < self.flood_caution_depth_m:
            raise ValueError("flood_impassable_depth_m cannot be less than flood_caution_depth_m.")
        derived = {"provenance", "flood_closure_source", "setting_sources"}
        names = [n for n in type(self).model_fields if n not in derived]
        unknown = set(self.setting_sources) - set(names)
        if unknown:
            raise ValueError(f"Unknown setting_sources keys: {sorted(unknown)}")
        if self._submitted_sources is None:
            self._submitted_sources = dict(self.setting_sources)
        sources = {}
        for name in names:
            # An echoed-back policy keeps DEFAULT for values the client left at the default.
            echoed_default = (
                self.setting_sources.get(name) == "DEFAULT"
                and getattr(self, name) == type(self).model_fields[name].default
            )
            user_set = name in self.model_fields_set and not echoed_default
            sources[name] = "USER_DEFINED" if user_set else "DEFAULT"
        # Written through __dict__ so derived fields never count as user input.
        self.__dict__["setting_sources"] = sources
        self.__dict__["provenance"] = "USER_DEFINED" if "USER_DEFINED" in sources.values() else "SYSTEM_DEFAULT"
        self.__dict__["flood_closure_source"] = sources["flood_enable_impassable_closure"]
        if self.fire_heat_severe_index < self.fire_heat_caution_index:
            raise ValueError("fire_heat_severe_index cannot be less than fire_heat_caution_index.")
        if self.fire_severe_delay_multiplier < self.fire_caution_delay_multiplier:
            raise ValueError("fire_severe_delay_multiplier cannot be less than fire_caution_delay_multiplier.")
        if self.max_sample_spacing_m is not None:
            _assert_finite(self.max_sample_spacing_m, "max_sample_spacing_m")
        return self


    def resolve_resubmission(self, previous: RoadHazardPolicy | None) -> RoadHazardPolicy:
        """Attribute settings of an echoed-back policy that arrived without setting_sources.

        A policy counts as echoed if it carries a derived field or names every non-nullable
        setting. Any other policy is a partial one: each setting present is the caller's.
        Raises ValueError where a default value cannot be safely attributed.
        """
        fields = type(self).model_fields
        derived = {"provenance", "flood_closure_source", "setting_sources"}
        names = [n for n in fields if n not in derived]
        sent = self.model_fields_set
        echoed = bool(sent & derived) or all(n in sent for n in names if fields[n].default is not None)
        if not echoed:
            return self
        sources = dict(self.setting_sources)
        ambiguous = []
        for name in names:
            if name not in sent or name in (self._submitted_sources or {}):
                continue
            value = getattr(self, name)
            if previous is not None and value == getattr(previous, name):
                sources[name] = previous.setting_sources[name]
            elif value == fields[name].default:
                ambiguous.append(name)
            else:
                sources[name] = "USER_DEFINED"
        if ambiguous:
            raise ValueError(
                "Cannot tell whether these default values are intentional: "
                f"{', '.join(ambiguous)}. Send setting_sources for them (DEFAULT or USER_DEFINED), "
                "or send only the settings you want to set."
            )
        resolved = self.model_copy()
        resolved.__dict__["setting_sources"] = sources
        resolved.__dict__["provenance"] = "USER_DEFINED" if "USER_DEFINED" in sources.values() else "SYSTEM_DEFAULT"
        resolved.__dict__["flood_closure_source"] = sources["flood_enable_impassable_closure"]
        return resolved


class EvacuationConfigureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident: IncidentConfig
    additional_incidents: list[IncidentConfig] = Field(default_factory=list, max_length=3)
    policy: RoadHazardPolicy = Field(default_factory=RoadHazardPolicy)

    @model_validator(mode="after")
    def check_unique_linked_scenarios(self) -> "EvacuationConfigureRequest":
        all_inc = [self.incident, *self.additional_incidents]
        if len(all_inc) > 4:
            raise ValueError("Maximum 4 incidents (1 primary + 3 additional) per evacuation scenario.")
        seen_sids: set[str] = set()
        for inc in all_inc:
            if inc.linked_scenario_id:
                if inc.linked_scenario_id in seen_sids:
                    raise ValueError(f"Duplicate linked_scenario_id '{inc.linked_scenario_id}' in incident list.")
                seen_sids.add(inc.linked_scenario_id)
        return self


class ManualRoadClosureOverride(BaseModel):
    edge_id: str = Field(..., min_length=1, max_length=200)
    reason: str = Field(default="User-designated closure", max_length=240)
    provenance: Literal["USER_DEFINED"] = "USER_DEFINED"


class EvacuationClosuresRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["close", "reopen", "replace"] = "close"
    edge_ids: list[str] = Field(default_factory=list, max_length=5000)
    reason: str = Field(default="User-designated closure", max_length=240)


class EvacuationRoadHazardFinding(BaseModel):
    hazard_type: Literal["FLOOD", "FIRE", "EARTHQUAKE", "OTHER"]
    status: RoadStatus
    metric_name: str
    metric_value: float | None = None
    metric_unit: str
    provenance: EvacuationProvenance
    source_scenario_id: str | None = None
    sampled_points: int = Field(default=0, ge=0)
    covered_points: int = Field(default=0, ge=0)
    missing_points: int = Field(default=0, ge=0)
    coverage_state: HazardCoverageState
    applied_threshold: float | None = None
    applied_threshold_unit: str | None = None
    threshold_provenance: Literal["SYSTEM_DEFAULT", "USER_DEFINED"] = "SYSTEM_DEFAULT"
    threshold_setting: str | None = None  # policy field that supplied applied_threshold
    note: str = ""


class EvacuationRoadAssessment(BaseModel):
    edge_id: str
    road_name: str
    road_class: str
    length_m: float = Field(..., ge=0.0)
    geometry: list[list[float]] = Field(default_factory=list)
    overall_status: RoadStatus
    manual_closure: bool = False
    manual_closure_reason: str | None = None
    manual_closure_provenance: Literal["USER_DEFINED"] | None = None
    is_blocked_by_policy: bool = False
    impassability_note: str = ""
    sampled_point_count: int = Field(..., ge=0)
    original_vertex_count: int = Field(default=0, ge=0)
    sampling_interval_m: float = Field(..., gt=0.0)
    sample_cap_hit: bool = False
    omitted_interpolated_segments: int = Field(default=0, ge=0)
    coverage_state: HazardCoverageState
    delay_multiplier: float | None = Field(default=None, ge=1.0)
    findings: list[EvacuationRoadHazardFinding] = Field(default_factory=list)


class EvacuationAssessmentCoverage(BaseModel):
    total_graph_edges: int = Field(default=0, ge=0)
    assessed_edges: int = Field(default=0, ge=0)
    returned_edges: int = Field(default=0, ge=0)
    unassessed_edges: int = Field(default=0, ge=0)
    fully_covered_edges: int = Field(default=0, ge=0)
    partially_covered_edges: int = Field(default=0, ge=0)
    unavailable_edges: int = Field(default=0, ge=0)
    manually_closed_edges: int = Field(default=0, ge=0)
    passable_screened_edges: int = Field(default=0, ge=0)
    exposed_caution_edges: int = Field(default=0, ge=0)
    hazard_impacted_edges: int = Field(default=0, ge=0)
    coverage_pct: float = Field(default=0.0, ge=0.0, le=100.0)


class EvacuationAssessRoadsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Optional explicit edge subset; if omitted, assesses the full active RoadGraph.
    edge_ids: list[str] | None = Field(default=None, max_length=50_000)
    max_returned_edges: int = Field(default=250, ge=1, le=2000)
    # Accepted purely to prove the invariant that nearby exposed buildings never auto-close roads.
    nearby_exposed_building_ids: list[str] = Field(default_factory=list, max_length=5000)


class EvacuationRoadAssessmentResponse(BaseModel):
    scenario_id: str
    effective_policy: RoadHazardPolicy = Field(default_factory=RoadHazardPolicy)
    flood_closure_source: Literal["DEFAULT", "USER_DEFINED"] = "DEFAULT"
    stale: bool = False
    stale_reason: str | None = None
    model_version: str = EVACUATION_MODEL_VERSION
    incident_type: IncidentType | None = None
    linked_hazard: LinkedHazardRef | None = None
    linked_hazards: list[LinkedHazardRef] = Field(default_factory=list)
    sampling_interval_m: float = Field(default=25.0, gt=0.0)
    coverage: EvacuationAssessmentCoverage
    truncated_response: bool = False
    roads: list[EvacuationRoadAssessment] = Field(default_factory=list)
    manual_closures: list[ManualRoadClosureOverride] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str = EVACUATION_MODEL_DISCLAIMER
    assessed_at: str | None = None


class EvacuationDiagnosticsResponse(BaseModel):
    scenario_id: str
    road_assessments_stale: bool = False
    stale_reason: str | None = None
    model_version: str = EVACUATION_MODEL_VERSION
    framework_only: bool = True
    incident: IncidentConfig | None = None
    additional_incidents: list[IncidentConfig] = Field(default_factory=list)
    linked_hazard: LinkedHazardRef | None = None
    linked_hazards: list[LinkedHazardRef] = Field(default_factory=list)
    policy: RoadHazardPolicy
    road_graph_available: bool = False
    road_graph_edge_count: int = Field(default=0, ge=0)
    coverage: EvacuationAssessmentCoverage
    manual_closure_count: int = Field(default=0, ge=0)
    hazard_grid_complete: bool = False
    missing_inputs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    disclaimer: str = EVACUATION_MODEL_DISCLAIMER
    updated_at: str
