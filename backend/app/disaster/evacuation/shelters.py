"""Step 6.5.2: Shelter registry, unapproved facility candidates, snapping & hazard screening.

Strict honesty rules:
- capacity_persons=None means UNAVAILABLE (never unlimited).
- capacity_persons=0 means EXPLICIT_ZERO.
- Mapped facilities (hospitals, schools, parks, stations) stay UNAPPROVED_CANDIDATE;
  never auto-promoted to approved shelters.
- Empty facility datasets explicitly report: 'No mapped facilities available in the current dataset.'
- Coordinate snapping uses the existing vehicular RoadGraph with strict max_snap_distance_m;
  distant or un-snappable points return UNROUTABLE.
- Shelter hazard screening preserves user-entered operational_status independently.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, model_validator, ConfigDict

from app.disaster.evacuation.incident import ResolvedIncidentSnapshot
from app.disaster.evacuation.schemas import EvacuationProvenance, RoadHazardPolicy
from app.disaster.fire.fuel import STATE_BURNED, STATE_BURNING
from app.traffic.road_graph import RoadGraph, haversine_m

MAX_SHELTERS = 100
MAX_FACILITY_CANDIDATES = 500
MAX_SNAP_EXPANSIONS = 25_000
EMPTY_FACILITIES_MESSAGE = "No mapped facilities available in the current dataset."

ShelterApprovalStatus = Literal["USER_DESIGNATED", "OFFICIAL_SOURCED", "UNAPPROVED_CANDIDATE"]
ShelterOperationalStatus = Literal["OPEN", "FULL", "CLOSED", "HAZARD_EXPOSED", "UNKNOWN"]
ShelterCapacityStatus = Literal["SPECIFIED", "EXPLICIT_ZERO", "UNAVAILABLE"]
ShelterTransportMode = Literal["vehicle", "emergency", "bus"]
ShelterHazardStatus = Literal["HAZARD_EXPOSED", "NOT_EXPOSED_SCREENED", "UNKNOWN", "UNAVAILABLE"]
FacilityCandidateCategory = Literal["hospital", "education", "bus_station", "railway_station", "park"]


def _assert_finite(val: float, name: str) -> None:
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite.")


def _wrap_lon_delta_deg(dlon: float) -> float:
    """Return shortest signed longitude difference in [-180, 180] degrees (antimeridian-safe)."""
    return ((dlon + 180.0) % 360.0) - 180.0


class SnapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    max_snap_distance_m: float = Field(default=250.0, gt=0.0, le=2000.0)

    @model_validator(mode="after")
    def check_finite(self) -> "SnapRequest":
        _assert_finite(self.lat, "lat")
        _assert_finite(self.lon, "lon")
        _assert_finite(self.max_snap_distance_m, "max_snap_distance_m")
        return self


class SnapResult(BaseModel):
    status: Literal["SNAPPED", "UNROUTABLE"]
    query_lat: float
    query_lon: float
    max_snap_distance_m: float
    snapped_node_id: str | None = None
    snapped_node_distance_m: float | None = None
    snapped_edge_id: str | None = None
    snapped_edge_distance_m: float | None = None
    in_degree: int | None = None
    out_degree: int | None = None
    routable_as_origin: bool | None = None
    routable_as_destination: bool | None = None
    component_id: int | None = None
    in_largest_weak_component: bool | None = None
    in_largest_component: bool | None = None
    connected_components: int = 0
    nodes_checked: int = 0
    edges_checked: int = 0
    search_complete: bool = True
    search_limit_reached: bool = False
    note: str = ""


def _point_to_polyline_dist_m(lat: float, lon: float, geometry: list[list[float]]) -> float:
    if not geometry:
        return math.inf
    if len(geometry) == 1:
        return haversine_m(lon, lat, float(geometry[0][0]), float(geometry[0][1]))
    cos_lat = max(0.05, math.cos(math.radians(lat)))
    best = math.inf
    for i in range(len(geometry) - 1):
        lon1, lat1 = float(geometry[i][0]), float(geometry[i][1])
        lon2, lat2 = float(geometry[i + 1][0]), float(geometry[i + 1][1])
        # Antimeridian-safe shortest signed longitude offsets relative to query point.
        x1 = _wrap_lon_delta_deg(lon1 - lon) * 111320.0 * cos_lat
        y1 = (lat1 - lat) * 111320.0
        dx = _wrap_lon_delta_deg(lon2 - lon1) * 111320.0 * cos_lat
        dy = (lat2 - lat1) * 111320.0
        seg2 = dx * dx + dy * dy
        if seg2 <= 1e-12:
            d = math.hypot(x1, y1)
        else:
            t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / seg2))
            d = math.hypot(x1 + t * dx, y1 + t * dy)
        if d < best:
            best = d
    return best


def snap_coord_to_graph(
    graph: RoadGraph | None,
    lat: float,
    lon: float,
    *,
    max_snap_distance_m: float = 250.0,
    max_expansions: int = MAX_SNAP_EXPANSIONS,
) -> SnapResult:
    """Deterministically snap a WGS84 coordinate to the vehicular RoadGraph."""
    if graph is None or not graph.nodes:
        return SnapResult(
            status="UNROUTABLE",
            query_lat=lat,
            query_lon=lon,
            max_snap_distance_m=max_snap_distance_m,
            note="No active vehicular road graph built.",
        )

    limit_hit = False
    best_node: str | None = None
    best_node_d = math.inf
    nodes_checked = 0
    for nid in sorted(graph.nodes.keys()):
        if nodes_checked >= max_expansions:
            limit_hit = True
            break
        n = graph.nodes[nid]
        d = haversine_m(lon, lat, n.lon, n.lat)
        nodes_checked += 1
        if d < best_node_d or (d == best_node_d and (best_node is None or nid < best_node)):
            best_node_d = d
            best_node = nid

    best_edge: str | None = None
    best_edge_d = math.inf
    edges_checked = 0
    for eid in sorted(graph.edges.keys()):
        if edges_checked >= max_expansions:
            limit_hit = True
            break
        e = graph.edges[eid]
        d = _point_to_polyline_dist_m(lat, lon, e.geometry)
        edges_checked += 1
        if d < best_edge_d or (d == best_edge_d and (best_edge is None or eid < best_edge)):
            best_edge_d = d
            best_edge = eid

    # Defect 3: If search limit was reached, we cannot mathematically guarantee global nearest.
    if limit_hit:
        return SnapResult(
            status="UNROUTABLE",
            query_lat=lat,
            query_lon=lon,
            max_snap_distance_m=max_snap_distance_m,
            snapped_node_id=None,
            snapped_node_distance_m=round(best_node_d, 2) if math.isfinite(best_node_d) else None,
            snapped_edge_id=None,
            snapped_edge_distance_m=round(best_edge_d, 2) if math.isfinite(best_edge_d) else None,
            connected_components=graph.connected_components,
            nodes_checked=nodes_checked,
            edges_checked=edges_checked,
            search_complete=False,
            search_limit_reached=True,
            note=f"Search expansion cap ({max_expansions}) reached; incomplete search cannot guarantee nearest road.",
        )

    node_ok = best_node is not None and best_node_d <= max_snap_distance_m
    edge_ok = best_edge is not None and best_edge_d <= max_snap_distance_m
    if not node_ok and not edge_ok:
        return SnapResult(
            status="UNROUTABLE",
            query_lat=lat,
            query_lon=lon,
            max_snap_distance_m=max_snap_distance_m,
            snapped_node_distance_m=round(best_node_d, 2) if math.isfinite(best_node_d) else None,
            snapped_edge_distance_m=round(best_edge_d, 2) if math.isfinite(best_edge_d) else None,
            connected_components=graph.connected_components,
            nodes_checked=nodes_checked,
            edges_checked=edges_checked,
            search_complete=True,
            search_limit_reached=False,
            note=f"No road node or edge within max_snap_distance_m ({max_snap_distance_m:.1f} m).",
        )

    # Defect 4: Expose directed in_degree/out_degree and true weak-component membership
    # (component_id == 0), NOT Traffic's out_adj-filtered largest_component_nodes.
    ref_nid: str | None = None
    if node_ok and best_node is not None:
        ref_nid = best_node
    elif edge_ok and best_edge is not None:
        ref_nid = graph.edges[best_edge].to_node

    comp_id: int | None = None
    in_weak_largest: bool | None = None
    in_deg: int | None = None
    out_deg: int | None = None
    as_orig: bool | None = None
    as_dest: bool | None = None
    if ref_nid is not None and ref_nid in graph.nodes:
        nd = graph.nodes[ref_nid]
        comp_id = nd.component_id
        in_weak_largest = (nd.component_id == 0)
        in_deg = nd.in_degree
        out_deg = nd.out_degree
        as_orig = out_deg > 0
        as_dest = in_deg > 0

    note = "Snapped to vehicular road graph."
    if in_weak_largest is False:
        note = f"Snapped to disconnected weak component {comp_id} (outside largest weak component)."
    elif as_orig is False and as_dest is True:
        note = "Snapped to directed sink node (valid arrival destination, cannot originate trips)."
    elif as_orig is True and as_dest is False:
        note = "Snapped to directed source node (valid origin, no incoming edges)."

    return SnapResult(
        status="SNAPPED",
        query_lat=lat,
        query_lon=lon,
        max_snap_distance_m=max_snap_distance_m,
        snapped_node_id=best_node if node_ok else None,
        snapped_node_distance_m=round(best_node_d, 2) if math.isfinite(best_node_d) else None,
        snapped_edge_id=best_edge if edge_ok else None,
        snapped_edge_distance_m=round(best_edge_d, 2) if math.isfinite(best_edge_d) else None,
        in_degree=in_deg,
        out_degree=out_deg,
        routable_as_origin=as_orig,
        routable_as_destination=as_dest,
        component_id=comp_id,
        in_largest_weak_component=in_weak_largest,
        in_largest_component=in_weak_largest,
        connected_components=graph.connected_components,
        nodes_checked=nodes_checked,
        edges_checked=edges_checked,
        search_complete=True,
        search_limit_reached=False,
        note=note,
    )


class ShelterInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shelter_id: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=140)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    approval_status: ShelterApprovalStatus = "USER_DESIGNATED"
    capacity_persons: int | None = Field(default=None, ge=0)
    operational_status: ShelterOperationalStatus = "UNKNOWN"
    permitted_modes: list[ShelterTransportMode] = Field(default_factory=lambda: ["vehicle", "emergency"])
    provenance: EvacuationProvenance = "USER_DEFINED"
    description: str = Field(default="", max_length=320)
    max_snap_distance_m: float = Field(default=250.0, gt=0.0, le=2000.0)

    @model_validator(mode="after")
    def check_finite(self) -> "ShelterInput":
        _assert_finite(self.lat, "lat")
        _assert_finite(self.lon, "lon")
        _assert_finite(self.max_snap_distance_m, "max_snap_distance_m")
        return self


class FacilityCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=160)
    category: FacilityCandidateCategory
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    source: str = Field(default="OSM/Overpass", min_length=1, max_length=120)
    provenance: EvacuationProvenance = "DERIVED"

    @model_validator(mode="after")
    def check_finite(self) -> "FacilityCandidateInput":
        _assert_finite(self.lat, "lat")
        _assert_finite(self.lon, "lon")
        return self


class FacilityCandidateRecord(BaseModel):
    candidate_id: str
    name: str
    category: FacilityCandidateCategory
    lat: float
    lon: float
    approval_status: Literal["UNAPPROVED_CANDIDATE"] = "UNAPPROVED_CANDIDATE"
    capacity_persons: None = None
    capacity_status: Literal["UNAVAILABLE"] = "UNAVAILABLE"
    source: str
    provenance: EvacuationProvenance
    note: str = "Mapped facility category does NOT establish approved emergency shelter suitability."


class ShelterHazardFinding(BaseModel):
    hazard_type: Literal["FLOOD", "FIRE", "EARTHQUAKE", "OTHER"]
    hazard_status: ShelterHazardStatus
    metric_name: str | None = None
    metric_value: float | None = None
    metric_unit: str | None = None
    provenance: EvacuationProvenance = "UNAVAILABLE"
    source_scenario_id: str | None = None
    note: str = ""


class ShelterRecord(BaseModel):
    shelter_id: str
    name: str
    lat: float
    lon: float
    approval_status: ShelterApprovalStatus
    capacity_persons: int | None = None
    capacity_status: ShelterCapacityStatus
    operational_status: ShelterOperationalStatus
    permitted_modes: list[ShelterTransportMode]
    provenance: EvacuationProvenance
    description: str = ""
    snapped_node_id: str | None = None
    snapped_edge_id: str | None = None
    snap_distance_m: float | None = None
    snap_status: Literal["SNAPPED", "UNROUTABLE"] = "UNROUTABLE"
    search_complete: bool = True
    in_degree: int | None = None
    out_degree: int | None = None
    routable_as_origin: bool | None = None
    routable_as_destination: bool | None = None
    component_id: int | None = None
    in_largest_weak_component: bool | None = None
    in_largest_component: bool | None = None
    hazard_status: ShelterHazardStatus = "UNAVAILABLE"
    hazard_verification_status: Literal["SCREENED_NOT_EXPOSED", "EXPOSED", "UNKNOWN_OR_UNAVAILABLE", "NOT_ASSESSED"] = "NOT_ASSESSED"
    hazard_metric_name: str | None = None
    hazard_metric_value: float | None = None
    hazard_metric_unit: str | None = None
    hazard_provenance: EvacuationProvenance = "UNAVAILABLE"
    hazard_source_scenario_id: str | None = None
    hazard_note: str = ""
    hazard_findings: list[ShelterHazardFinding] = Field(default_factory=list)
    eligible_for_capacity_assignment: bool = False


class EvacuationSheltersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shelters: list[ShelterInput] = Field(default_factory=list, max_length=MAX_SHELTERS)
    facility_candidates: list[FacilityCandidateInput] = Field(
        default_factory=list, max_length=MAX_FACILITY_CANDIDATES
    )


class EvacuationSheltersResponse(BaseModel):
    scenario_id: str
    shelter_count: int = Field(default=0, ge=0)
    approved_open_with_capacity_count: int = Field(default=0, ge=0)
    eligible_open_capacity_persons: int = Field(default=0, ge=0)
    unavailable_capacity_count: int = Field(default=0, ge=0)
    explicit_zero_capacity_count: int = Field(default=0, ge=0)
    total_known_capacity_persons: int | None = None
    candidate_count: int = Field(default=0, ge=0)
    derived_state_refreshed: bool = False
    refresh_note: str = ""
    shelters: list[ShelterRecord] = Field(default_factory=list)
    note: str = (
        "Missing capacity remains UNAVAILABLE (never unlimited). Unapproved candidates "
        "are kept separate and are NEVER auto-promoted to approved shelters. "
        "Shelter hazard screening does not infer structural safety."
    )
    updated_at: str


class EvacuationFacilityCandidatesResponse(BaseModel):
    scenario_id: str
    total_candidates: int = Field(default=0, ge=0)
    returned_candidates: int = Field(default=0, ge=0)
    truncated: bool = False
    candidates: list[FacilityCandidateRecord] = Field(default_factory=list)
    message: str


def screen_shelter_hazard(
    lat: float,
    lon: float,
    snapshot: ResolvedIncidentSnapshot | None,
    policy: RoadHazardPolicy,
) -> tuple[ShelterHazardStatus, str | None, float | None, str | None, EvacuationProvenance, str | None, str]:
    """Screen a shelter point against the active read-only hazard snapshot without changing operational_status."""
    if snapshot is None:
        return ("UNAVAILABLE", None, None, None, "UNAVAILABLE", None, "No incident configured for shelter screening.")

    if snapshot.incident_type == "FLOOD":
        if snapshot.flood is None:
            return ("UNAVAILABLE", "estimated_water_depth", None, "m", "UNAVAILABLE", snapshot.linked_ref.scenario_id if snapshot.linked_ref else None, "Flood grid unavailable.")
        d, ok = snapshot.flood.sample_depth(lat, lon)
        if not ok or d is None:
            return ("UNAVAILABLE", "estimated_water_depth", None, "m", "UNAVAILABLE", snapshot.flood.scenario_id, "NoData or outside flood grid; NOT assumed safe.")
        if d >= policy.flood_caution_depth_m:
            return ("HAZARD_EXPOSED", "estimated_water_depth", round(d, 4), "m", "ESTIMATED", snapshot.flood.scenario_id, "Estimated depth meets/exceeds USER_DEFINED caution threshold.")
        return ("NOT_EXPOSED_SCREENED", "estimated_water_depth", round(d, 4), "m", "ESTIMATED", snapshot.flood.scenario_id, "Screening only; does not establish structural safety.")

    if snapshot.incident_type == "FIRE":
        if snapshot.fire is None:
            return ("UNAVAILABLE", "relative_heat_index", None, "0-100_relative_index", "UNAVAILABLE", snapshot.linked_ref.scenario_id if snapshot.linked_ref else None, "Fire grid unavailable.")
        st, h_val, ok = snapshot.fire.sample_fire(lat, lon)
        if not ok or st is None or h_val is None:
            return ("UNAVAILABLE", "relative_heat_index", None, "0-100_relative_index", "UNAVAILABLE", snapshot.fire.scenario_id, "NoData or outside fire grid; NOT assumed safe.")
        if st in (STATE_BURNING, STATE_BURNED) or h_val >= policy.fire_heat_caution_index:
            return ("HAZARD_EXPOSED", "relative_heat_index", round(h_val, 2), "0-100_relative_index", "SIMULATED", snapshot.fire.scenario_id, "Fire cell or dimensionless heat index >= caution threshold.")
        return ("NOT_EXPOSED_SCREENED", "relative_heat_index", round(h_val, 2), "0-100_relative_index", "SIMULATED", snapshot.fire.scenario_id, "Screening only; dimensionless 0–100 index.")

    if snapshot.incident_type == "EARTHQUAKE":
        if snapshot.earthquake is None:
            return ("UNAVAILABLE", "relative_shaking_index", None, "0-100_relative_index", "UNAVAILABLE", snapshot.linked_ref.scenario_id if snapshot.linked_ref else None, "Earthquake grid unavailable.")
        val, ok = snapshot.earthquake.sample_shaking(lat, lon)
        if not ok or val is None:
            return ("UNAVAILABLE", "relative_shaking_index", None, "0-100_relative_index", "UNAVAILABLE", snapshot.earthquake.scenario_id, "Outside earthquake shaking radius; NOT assumed safe.")
        if val >= policy.earthquake_shaking_caution_index:
            return ("HAZARD_EXPOSED", "relative_shaking_index", round(val, 2), "0-100_relative_index", "ESTIMATED", snapshot.earthquake.scenario_id, "Relative shaking index only; does NOT assess structural safety.")
        return ("UNKNOWN", "relative_shaking_index", round(val, 2), "0-100_relative_index", "ESTIMATED", snapshot.earthquake.scenario_id, "Structural seismic safety data unavailable.")

    if snapshot.incident_type == "OTHER" and snapshot.manual is not None:
        inside = snapshot.manual.contains(lat, lon)
        return (
            "HAZARD_EXPOSED" if inside else "NOT_EXPOSED_SCREENED",
            "manual_zone_contains",
            1.0 if inside else 0.0,
            "bool_flag",
            "USER_DEFINED",
            None,
            "Manual USER_DEFINED incident zone; no physical hazard measurement fabricated.",
        )

    return ("UNAVAILABLE", None, None, None, "UNAVAILABLE", None, "Hazard screening data unavailable.")


def build_shelter_records(
    scenario_id: str,
    req: EvacuationSheltersRequest,
    graph: RoadGraph | None,
    snapshot: ResolvedIncidentSnapshot | None,
    policy: RoadHazardPolicy,
    updated_at: str,
    *,
    snapshots: list[ResolvedIncidentSnapshot] | None = None,
    refreshed: bool = False,
    refresh_note: str = "",
) -> tuple[EvacuationSheltersResponse, list[FacilityCandidateRecord]]:
    if len(req.shelters) > MAX_SHELTERS:
        raise ValueError(f"Shelter count ({len(req.shelters)}) exceeds limit ({MAX_SHELTERS}).")
    if len(req.facility_candidates) > MAX_FACILITY_CANDIDATES:
        raise ValueError(f"Facility candidate count ({len(req.facility_candidates)}) exceeds limit ({MAX_FACILITY_CANDIDATES}).")

    active_snaps: list[ResolvedIncidentSnapshot] = (
        list(snapshots) if snapshots is not None else ([snapshot] if snapshot is not None else [])
    )

    seen_ids: set[str] = set()
    records: list[ShelterRecord] = []
    unavail_cap = 0
    zero_cap = 0
    known_cap = 0
    eligible_open_cap = 0
    any_cap = False
    eligible_cnt = 0

    for s in req.shelters:
        if s.shelter_id in seen_ids:
            raise ValueError(f"Duplicate shelter_id '{s.shelter_id}'.")
        seen_ids.add(s.shelter_id)

        if s.capacity_persons is None:
            cap_status: ShelterCapacityStatus = "UNAVAILABLE"
            unavail_cap += 1
        elif s.capacity_persons == 0:
            cap_status = "EXPLICIT_ZERO"
            zero_cap += 1
            known_cap += 0
            any_cap = True
        else:
            cap_status = "SPECIFIED"
            known_cap += s.capacity_persons
            any_cap = True

        snap = snap_coord_to_graph(graph, s.lat, s.lon, max_snap_distance_m=s.max_snap_distance_m)

        findings: list[ShelterHazardFinding] = []
        for sn in active_snaps:
            hs, hn, hv, hu, hp, hsrc, hnote = screen_shelter_hazard(s.lat, s.lon, sn, policy)
            findings.append(
                ShelterHazardFinding(
                    hazard_type=sn.incident_type,  # type: ignore[arg-type]
                    hazard_status=hs,
                    metric_name=hn,
                    metric_value=hv,
                    metric_unit=hu,
                    provenance=hp,
                    source_scenario_id=hsrc,
                    note=hnote,
                )
            )

        if not findings:
            h_status, h_name, h_val, h_unit, h_prov, h_src, h_note = screen_shelter_hazard(
                s.lat, s.lon, None, policy
            )
            h_verif: Literal["SCREENED_NOT_EXPOSED", "EXPOSED", "UNKNOWN_OR_UNAVAILABLE", "NOT_ASSESSED"] = "NOT_ASSESSED"
        else:
            statuses = {f.hazard_status for f in findings}
            if "HAZARD_EXPOSED" in statuses:
                primary = next(f for f in findings if f.hazard_status == "HAZARD_EXPOSED")
                h_verif = "EXPOSED"
            elif any(f.hazard_status != "NOT_EXPOSED_SCREENED" for f in findings):
                primary = next(f for f in findings if f.hazard_status != "NOT_EXPOSED_SCREENED")
                h_verif = "UNKNOWN_OR_UNAVAILABLE"
            else:
                primary = findings[0]
                h_verif = "SCREENED_NOT_EXPOSED"
            h_status = primary.hazard_status
            h_name = primary.metric_name
            h_val = primary.metric_value
            h_unit = primary.metric_unit
            h_prov = primary.provenance
            h_src = primary.source_scenario_id
            h_note = primary.note

        # Step 6.5.2.3 strict allocation eligibility:
        # Requires ALL of: approved, OPEN, positive known capacity, complete SNAPPED snap,
        # at least one configured incident assessment, and EVERY finding explicitly NOT_EXPOSED_SCREENED.
        # HAZARD_EXPOSED, UNKNOWN, UNAVAILABLE, NOT_ASSESSED, partial/NoData, deleted links,
        # and incomplete snap searches all yield eligible_for_capacity_assignment = False
        # while keeping their statuses distinct (never confusing UNKNOWN with confirmed exposure).
        all_verified_not_exposed = len(findings) > 0 and all(
            f.hazard_status == "NOT_EXPOSED_SCREENED" for f in findings
        )
        is_eligible = (
            s.approval_status in ("USER_DESIGNATED", "OFFICIAL_SOURCED")
            and s.operational_status == "OPEN"
            and s.capacity_persons is not None
            and s.capacity_persons > 0
            and snap.status == "SNAPPED"
            and snap.search_complete is True
            and all_verified_not_exposed
        )
        if is_eligible:
            eligible_cnt += 1
            eligible_open_cap += s.capacity_persons or 0

        records.append(
            ShelterRecord(
                shelter_id=s.shelter_id,
                name=s.name,
                lat=s.lat,
                lon=s.lon,
                approval_status=s.approval_status,
                capacity_persons=s.capacity_persons,
                capacity_status=cap_status,
                operational_status=s.operational_status,  # NEVER overwritten by hazard_status!
                permitted_modes=list(s.permitted_modes),
                provenance=s.provenance,
                description=s.description,
                snapped_node_id=snap.snapped_node_id,
                snapped_edge_id=snap.snapped_edge_id,
                snap_distance_m=snap.snapped_node_distance_m if snap.snapped_node_id else snap.snapped_edge_distance_m,
                snap_status=snap.status,
                search_complete=snap.search_complete,
                in_degree=snap.in_degree,
                out_degree=snap.out_degree,
                routable_as_origin=snap.routable_as_origin,
                routable_as_destination=snap.routable_as_destination,
                component_id=snap.component_id,
                in_largest_weak_component=snap.in_largest_weak_component,
                in_largest_component=snap.in_largest_weak_component,
                hazard_status=h_status,
                hazard_verification_status=h_verif,
                hazard_metric_name=h_name,
                hazard_metric_value=h_val,
                hazard_metric_unit=h_unit,
                hazard_provenance=h_prov,
                hazard_source_scenario_id=h_src,
                hazard_note=h_note,
                hazard_findings=findings,
                eligible_for_capacity_assignment=is_eligible,
            )
        )

    # Defect 8: Reject duplicate candidate_id explicitly (never silently skip!).
    candidates: list[FacilityCandidateRecord] = []
    seen_cids: set[str] = set()
    for fc in req.facility_candidates:
        if fc.candidate_id in seen_cids:
            raise ValueError(f"Duplicate facility candidate_id '{fc.candidate_id}'.")
        seen_cids.add(fc.candidate_id)
        candidates.append(
            FacilityCandidateRecord(
                candidate_id=fc.candidate_id,
                name=fc.name,
                category=fc.category,
                lat=fc.lat,
                lon=fc.lon,
                approval_status="UNAPPROVED_CANDIDATE",  # forced — never auto-promoted!
                capacity_persons=None,
                capacity_status="UNAVAILABLE",
                source=fc.source,
                provenance=fc.provenance,
            )
        )

    resp = EvacuationSheltersResponse(
        scenario_id=scenario_id,
        shelter_count=len(records),
        approved_open_with_capacity_count=eligible_cnt,
        eligible_open_capacity_persons=eligible_open_cap,
        unavailable_capacity_count=unavail_cap,
        explicit_zero_capacity_count=zero_cap,
        total_known_capacity_persons=known_cap if any_cap else None,
        candidate_count=len(candidates),
        derived_state_refreshed=refreshed,
        refresh_note=refresh_note,
        shelters=records,
        updated_at=updated_at,
    )
    return resp, candidates
