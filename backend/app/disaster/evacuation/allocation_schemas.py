"""Strict Pydantic v2 schemas for Step 6.5.3: Multi-Destination Evacuation Route Allocation.

Safety caveats:
- Screening/planning model ONLY — never guarantees safe routes or official emergency access.
- Greedy deterministic allocation is NOT claimed to be globally optimal.
- Missing demand is never zero; missing shelter capacity is never unlimited;
  unknown/partial hazard coverage is never treated as confirmed safe.
"""

from __future__ import annotations

from app.disaster.evacuation.schemas import RoadHazardPolicy

import math
from typing import Literal

from pydantic import BaseModel, Field, model_validator, ConfigDict

ALLOCATION_MODEL_VERSION = "evac-alloc-0.5.3.2"
ALLOCATION_DISCLAIMER = (
    "Evacuation route allocation screening based on configured assumptions, greedy "
    "deterministic capacity assignment, and available road/hazard screening data. "
    "NOT a globally optimal solver, NOT an official evacuation order, and NOT a "
    "guarantee of road passability or emergency access."
)

AllocationStatus = Literal["EMPTY", "READY", "COMPLETED", "PARTIAL", "FAILED"]
CostMode = Literal["travel_time", "distance"]
MissingHazardPolicy = Literal["EXCLUDE_AFFECTED", "ALLOW_WITH_UNCERTAINTY"]
AllocationMethod = Literal["greedy_lowest_cost_reverse_dijkstra"]
UnallocatedReason = Literal[
    "NO_ELIGIBLE_SHELTER",
    "NO_DIRECTED_ROUTE",
    "SHELTER_CAPACITY_EXHAUSTED",
    "HAZARD_RESTRICTION",
    "ROAD_DATA_UNAVAILABLE",
    "INCOMPLETE_GRAPH_COVERAGE",
    "DEMAND_UNAVAILABLE",
    "DEMAND_INVALID",
    "COMPUTATION_LIMIT",
    "ROUTE_UNAVAILABLE_UNDER_RESTRICTIONS",
    "AVAILABLE_CAPACITY_UNREACHABLE",
    "VEHICLE_LOAD_EXCEEDS_REMAINING_CAPACITY",
]
RouteUncertainty = Literal["SCREENED_COVERED", "UNCERTAIN_COVERAGE", "UNVERIFIED_SPEED"]
ValidationSeverity = Literal["ERROR", "WARNING", "INFO"]


class AllocationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cost_mode: CostMode = "travel_time"
    missing_hazard_policy: MissingHazardPolicy = "EXCLUDE_AFFECTED"
    max_demand_zones: int = Field(default=50, ge=1, le=50)
    max_cohorts: int = Field(default=100, ge=1, le=100)
    max_eligible_shelters: int = Field(default=100, ge=1, le=100)
    max_routes: int = Field(default=500, ge=1, le=2000)
    max_graph_expansions: int = Field(default=25_000, ge=10, le=200_000)
    max_reconstructed_edges: int = Field(default=25_000, ge=10, le=200_000)
    max_computation_ms: float = Field(default=5_000.0, gt=0.0, le=30_000.0)
    max_geometry_points_per_route: int = Field(default=250, ge=2, le=2000)
    max_snap_distance_m: float = Field(default=250.0, gt=0.0, le=2000.0)

    @model_validator(mode="after")
    def check_finite(self) -> "AllocationPolicy":
        if not math.isfinite(self.max_computation_ms) or not math.isfinite(self.max_snap_distance_m):
            raise ValueError("AllocationPolicy numeric values must be finite.")
        return self


class AllocationRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy: AllocationPolicy = Field(default_factory=AllocationPolicy)


class AllocationValidationIssue(BaseModel):
    severity: ValidationSeverity
    code: str
    field: str
    entity_id: str | None = None
    message: str


class AllocationValidationResponse(BaseModel):
    scenario_id: str
    valid: bool
    can_run: bool
    graph_fingerprint: str | None = None
    eligible_shelter_count: int = Field(default=0, ge=0)
    demand_zone_count: int = Field(default=0, ge=0)
    cohort_count: int = Field(default=0, ge=0)
    road_graph_edges: int = Field(default=0, ge=0)
    issues: list[AllocationValidationIssue] = Field(default_factory=list)
    disclaimer: str = ALLOCATION_DISCLAIMER


ExclusionReason = Literal[
    "manual_closure",
    "flood_policy_closure",
    "fire_policy_closure",
    "hazard_data_unavailable",
    "partial_hazard_coverage",
    "incomplete_hazard_coverage",
]


class AllocationExcludedEdge(BaseModel):
    edge_id: str
    reason: ExclusionReason
    reasons: list[ExclusionReason] = Field(default_factory=list)
    overall_status: str


class AllocationRouteRecord(BaseModel):
    route_id: str
    zone_id: str
    cohort_id: str | None = None
    shelter_id: str
    origin_node_id: str
    destination_node_id: str
    origin_edge_id: str | None = None
    origin_edge_t: float | None = Field(default=None, ge=0.0, le=1.0)
    origin_access_coord: list[float] | None = None
    destination_edge_id: str | None = None
    destination_edge_t: float | None = Field(default=None, ge=0.0, le=1.0)
    destination_access_coord: list[float] | None = None
    partial_origin_distance_m: float = Field(default=0.0, ge=0.0)
    partial_destination_distance_m: float = Field(default=0.0, ge=0.0)
    allocated_persons: int = Field(default=0, ge=0)
    allocated_vehicles: int = Field(default=0, ge=0)
    demand_mode: Literal["persons", "vehicles"]
    edge_ids: list[str] = Field(default_factory=list)
    node_ids: list[str] = Field(default_factory=list)
    geometry: list[list[float]] = Field(default_factory=list)
    geometry_downsampled: bool = False
    distance_m: float = Field(..., ge=0.0)
    estimated_cost: float = Field(..., ge=0.0)
    estimated_travel_time_s: float | None = Field(default=None, ge=0.0)
    cost_unit: Literal["s", "m"]
    cost_provenance: Literal["VERIFIED", "ESTIMATED", "DERIVED", "UNAVAILABLE"] = "ESTIMATED"
    explored_nodes: int = Field(default=0, ge=0)
    routing_complete: bool = True
    graph_coverage_status: Literal["FULL", "PARTIAL", "UNAVAILABLE"] = "FULL"
    uncertainty_status: RouteUncertainty = "SCREENED_COVERED"
    uncertain_edge_count: int = Field(default=0, ge=0)
    restricted_edges_excluded_count: int = Field(default=0, ge=0)
    method: str = "reverse_multi_source_dijkstra"
    note: str = ""


class AllocationCohortOutcome(BaseModel):
    zone_id: str
    cohort_id: str | None = None
    label: str
    demand_mode: Literal["persons", "vehicles", "unavailable"]
    requested_persons: int | None = Field(default=None, ge=0)
    allocated_persons: int = Field(default=0, ge=0)
    unallocated_persons: int = Field(default=0, ge=0)
    requested_vehicles: int | None = Field(default=None, ge=0)
    allocated_vehicles: int = Field(default=0, ge=0)
    unallocated_vehicles: int = Field(default=0, ge=0)
    status: Literal["SERVED", "PARTIALLY_SERVED", "UNSERVED", "UNAVAILABLE", "EXPLICIT_ZERO", "NOT_EVALUATED"]
    unallocated_reason: UnallocatedReason | None = None
    route_count: int = Field(default=0, ge=0)
    note: str = ""


class AllocationShelterUsage(BaseModel):
    shelter_id: str
    name: str
    capacity_persons: int = Field(..., ge=0)
    allocated_persons: int = Field(default=0, ge=0)
    remaining_capacity_persons: int = Field(default=0, ge=0)
    utilization_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    route_count: int = Field(default=0, ge=0)


class AllocationSummaryMetrics(BaseModel):
    total_known_persons: int = Field(default=0, ge=0)
    allocated_persons: int = Field(default=0, ge=0)
    unallocated_persons: int = Field(default=0, ge=0)
    total_known_vehicles: int = Field(default=0, ge=0)
    allocated_vehicles: int = Field(default=0, ge=0)
    unallocated_vehicles: int = Field(default=0, ge=0)
    unavailable_demand_items: int = Field(default=0, ge=0)
    partially_known_zones: int = Field(default=0, ge=0)
    served_items: int = Field(default=0, ge=0)
    partially_served_items: int = Field(default=0, ge=0)
    unserved_items: int = Field(default=0, ge=0)
    explicit_zero_items: int = Field(default=0, ge=0)
    not_evaluated_items: int = Field(default=0, ge=0)
    eligible_shelters: int = Field(default=0, ge=0)
    used_shelters: int = Field(default=0, ge=0)
    total_eligible_capacity_persons: int = Field(default=0, ge=0)
    remaining_capacity_persons: int = Field(default=0, ge=0)
    total_routes_created: int = Field(default=0, ge=0)
    failures_by_reason: dict[str, int] = Field(default_factory=dict)


class AllocationResultResponse(BaseModel):
    scenario_id: str
    model_version: str = ALLOCATION_MODEL_VERSION
    status: AllocationStatus = "EMPTY"
    method: AllocationMethod = "greedy_lowest_cost_reverse_dijkstra"
    road_policy: RoadHazardPolicy | None = None
    policy: AllocationPolicy = Field(default_factory=AllocationPolicy)
    graph_fingerprint: str | None = None
    city_name: str | None = None
    complete: bool = True
    limit_reached: bool = False
    limit_reasons: list[str] = Field(default_factory=list)
    computation_ms: float = Field(default=0.0, ge=0.0)
    summary: AllocationSummaryMetrics = Field(default_factory=AllocationSummaryMetrics)
    outcomes: list[AllocationCohortOutcome] = Field(default_factory=list)
    shelter_usage: list[AllocationShelterUsage] = Field(default_factory=list)
    excluded_edges_count: int = Field(default=0, ge=0)
    excluded_edges_sample: list[AllocationExcludedEdge] = Field(default_factory=list)
    validation_issues: list[AllocationValidationIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    disclaimer: str = ALLOCATION_DISCLAIMER
    computed_at: str | None = None


class AllocationRoutesResponse(BaseModel):
    scenario_id: str
    status: AllocationStatus = "EMPTY"
    total_routes: int = Field(default=0, ge=0)
    returned_routes: int = Field(default=0, ge=0)
    truncated: bool = False
    routes: list[AllocationRouteRecord] = Field(default_factory=list)
    disclaimer: str = ALLOCATION_DISCLAIMER


class AllocationDiagnosticsResponse(BaseModel):
    scenario_id: str
    model_version: str = ALLOCATION_MODEL_VERSION
    status: AllocationStatus = "EMPTY"
    graph_fingerprint: str | None = None
    stale_or_invalidated: bool = False
    invalidation_reason: str | None = None
    road_policy: RoadHazardPolicy | None = None
    policy: AllocationPolicy = Field(default_factory=AllocationPolicy)
    complete: bool = True
    limit_reached: bool = False
    limit_reasons: list[str] = Field(default_factory=list)
    computation_ms: float = Field(default=0.0, ge=0.0)
    explored_nodes_total: int = Field(default=0, ge=0)
    reconstructed_edges_total: int = Field(default=0, ge=0)
    excluded_edges_count: int = Field(default=0, ge=0)
    excluded_edges_by_reason: dict[str, int] = Field(default_factory=dict)
    validation_issues: list[AllocationValidationIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    disclaimer: str = ALLOCATION_DISCLAIMER
    computed_at: str | None = None
