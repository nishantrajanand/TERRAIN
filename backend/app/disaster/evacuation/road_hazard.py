"""Full-polyline road hazard assessment & manual road closure manager (Step 6.5.1).

Reuses TERRAIN's existing RoadGraph via read-only imports without modifying Traffic.
Never uses midpoint-only checks, never treats missing hazard data as safe, and never
closes roads because of nearby exposed buildings.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction

from app.core.config import Settings
from app.disaster.earthquake.service import EarthquakeScreeningService
from app.disaster.evacuation.allocation import (
    AllocationSessionState,
    compute_hazard_revision_fingerprint,
    execute_allocation,
    validate_allocation_inputs,
)
from app.disaster.evacuation.allocation_routing import (
    build_edge_restriction_table,
    compute_graph_fingerprint,
    edge_segment_cost,
)
from app.disaster.evacuation.allocation_schemas import (
    AllocationDiagnosticsResponse,
    AllocationPolicy,
    AllocationResultResponse,
    AllocationRoutesResponse,
    AllocationRunRequest,
    AllocationValidationResponse,
)
from app.disaster.evacuation.demand import (
    EvacuationDemandRequest,
    EvacuationDemandResponse,
    build_demand_records,
)
from app.disaster.evacuation.incident import (
    ResolvedIncidentSnapshot,
    resolve_incident_snapshot,
)
from app.disaster.evacuation.shelters import (
    EMPTY_FACILITIES_MESSAGE,
    EvacuationFacilityCandidatesResponse,
    EvacuationSheltersRequest,
    EvacuationSheltersResponse,
    FacilityCandidateRecord,
    MAX_FACILITY_CANDIDATES,
    SnapRequest,
    SnapResult,
    build_shelter_records,
    snap_coord_to_graph,
)
from app.disaster.evacuation.simulation_engine import (
    EdgeSpec,
    RoutePlan,
    Segment,
    SimulationInputs,
)
from app.disaster.evacuation.simulation_schemas import MAX_SIM_ROUTE_SEGMENTS
from app.disaster.evacuation.schemas import (
    EVACUATION_MODEL_DISCLAIMER,
    EvacuationAssessRoadsRequest,
    EvacuationAssessmentCoverage,
    EvacuationClosuresRequest,
    EvacuationConfigureRequest,
    EvacuationDiagnosticsResponse,
    EvacuationRoadAssessment,
    EvacuationRoadAssessmentResponse,
    EvacuationRoadHazardFinding,
    HazardCoverageState,
    IncidentConfig,
    LinkedHazardRef,
    ManualRoadClosureOverride,
    RoadHazardPolicy,
    RoadStatus,
)
from app.disaster.fire.fuel import STATE_BURNED, STATE_BURNING
from app.disaster.fire.service import FireScreeningService
from app.disaster.flood.service import FloodScreeningService
from app.disaster.manager import DisasterScenarioManager, ResourceLimitError, ScenarioNotFoundError
from app.traffic.road_graph import RoadGraph, haversine_m

_STATUS_SEVERITY: dict[RoadStatus, int] = {
    "PASSABLE_SCREENED": 0,
    "HAZARD_DATA_UNAVAILABLE": 1,
    "EXPOSED_CAUTION": 2,
    "HAZARD_IMPACTED": 3,
    "MANUALLY_CLOSED": 4,
}

_STATIC_LIMITATIONS = [
    "Step 6.5.1 performs road-hazard screening and manual closures only — NO demand, shelter, route allocation, or evacuation vehicles yet.",
    "Nearby exposed buildings NEVER automatically close adjacent roads.",
    "Missing hazard coverage is reported as HAZARD_DATA_UNAVAILABLE (never assumed safe).",
    "Earthquake shaking index (0–100) and fire heat index (0–100) are dimensionless screening metrics, not structural collapse or °C forecasts.",
    "Flood thresholds are configurable screening parameters (system defaults unless overridden), not official vehicle-safety standards.",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def choose_sampling_interval_m(
    snapshot: ResolvedIncidentSnapshot | None, policy: RoadHazardPolicy
) -> float:
    if policy.max_sample_spacing_m is not None:
        return float(policy.max_sample_spacing_m)
    if snapshot is not None:
        cell_dim = snapshot.min_grid_cell_dim_m()
        if cell_dim is not None:
            # Sample at <= half a grid cell dimension, bounded in [10 m, 50 m].
            return round(max(10.0, min(50.0, cell_dim * 0.5)), 2)
    return 25.0


def sample_polyline_points(
    geometry: list[list[float]],
    interval_m: float,
    max_samples: int,
) -> tuple[list[tuple[float, float]], bool, int]:
    """Return ([(lat, lon), ...], cap_hit, omitted_interpolated_segments).

    STRICT INVARIANTS:
    - Always preserves start endpoint, end endpoint, AND EVERY original polyline vertex,
      even when `len(geometry) > max_samples` (never discards original geometry!).
    - Interpolates intermediate samples along segments longer than `interval_m` strictly
      within the remaining interpolation budget (`max_samples - len(geometry)`).
    - If any segment could not be fully interpolated due to the cap, sets `cap_hit=True`
      and records `omitted_interpolated_segments > 0` so downstream logic marks the edge
      `PARTIAL` coverage (NEVER silently `PASSABLE_SCREENED`).
    """
    if not geometry:
        return [], False, 0
    if len(geometry) == 1:
        return [(float(geometry[0][1]), float(geometry[0][0]))], False, 0

    safe_interval = max(1.0, interval_m)
    orig_count = len(geometry)
    interp_budget = max(0, max_samples - orig_count)
    cap_hit = orig_count > max_samples
    omitted_segments = 0

    pts: list[tuple[float, float]] = [(float(geometry[0][1]), float(geometry[0][0]))]
    for i in range(orig_count - 1):
        lon1, lat1 = float(geometry[i][0]), float(geometry[i][1])
        lon2, lat2 = float(geometry[i + 1][0]), float(geometry[i + 1][1])
        seg_len_m = haversine_m(lon1, lat1, lon2, lat2)
        if seg_len_m > safe_interval:
            needed = max(0, int(math.ceil(seg_len_m / safe_interval)) - 1)
            if needed > 0:
                if interp_budget >= needed:
                    for s in range(1, needed + 1):
                        t = s / (needed + 1)
                        pts.append((lat1 + (lat2 - lat1) * t, lon1 + (lon2 - lon1) * t))
                    interp_budget -= needed
                else:
                    # Insert only remaining budget evenly, mark segment as under-sampled.
                    if interp_budget > 0:
                        for s in range(1, interp_budget + 1):
                            t = s / (interp_budget + 1)
                            pts.append((lat1 + (lat2 - lat1) * t, lon1 + (lon2 - lon1) * t))
                        interp_budget = 0
                    cap_hit = True
                    omitted_segments += 1
        # Always retain the original vertex verbatim!
        pts.append((lat2, lon2))

    return pts, cap_hit, omitted_segments


def _coverage_state(covered: int, total: int) -> HazardCoverageState:
    if total <= 0 or covered <= 0:
        return "UNAVAILABLE"
    if covered < total:
        return "PARTIAL"
    return "FULL"


def evaluate_edge_against_snapshot(
    edge_id: str,
    road_name: str,
    road_class: str,
    length_m: float,
    geometry: list[list[float]],
    snapshot: ResolvedIncidentSnapshot | None,
    policy: RoadHazardPolicy,
    interval_m: float,
    manual_override: ManualRoadClosureOverride | None = None,
    *,
    snapshots: list[ResolvedIncidentSnapshot] | None = None,
) -> EvacuationRoadAssessment:
    """Assess one directed RoadGraph edge against one or more independent hazard snapshots."""
    active_snaps: list[ResolvedIncidentSnapshot] = (
        list(snapshots) if snapshots is not None else ([snapshot] if snapshot is not None else [])
    )
    samples, cap_hit, omitted_segs = sample_polyline_points(
        geometry, interval_m, policy.max_samples_per_edge
    )
    n_samples = len(samples)
    orig_vertex_count = len(geometry)
    findings: list[EvacuationRoadHazardFinding] = []
    delay_mult = 1.0
    blocked_by_policy = False
    impassability_note = ""

    for snapshot in active_snaps:
        if snapshot.incident_type == "FLOOD":
            if snapshot.flood is None:
                findings.append(
                    EvacuationRoadHazardFinding(
                        hazard_type="FLOOD",
                        status="HAZARD_DATA_UNAVAILABLE",
                        metric_name="estimated_water_depth",
                        metric_value=None,
                        metric_unit="m",
                        provenance="UNAVAILABLE",
                        source_scenario_id=snapshot.linked_ref.scenario_id if snapshot.linked_ref else None,
                        sampled_points=n_samples,
                        covered_points=0,
                        missing_points=n_samples,
                        coverage_state="UNAVAILABLE",
                        applied_threshold=policy.flood_caution_depth_m,
                        threshold_setting="flood_caution_depth_m",
                        applied_threshold_unit="m",
                        note=(snapshot.linked_ref.unavailable_reason if snapshot.linked_ref else None)
                        or "Flood depth grid unavailable.",
                    )
                )
            else:
                covered = 0
                max_depth: float | None = None
                for lat, lon in samples:
                    d, ok = snapshot.flood.sample_depth(lat, lon)
                    if ok and d is not None:
                        covered += 1
                        if max_depth is None or d > max_depth:
                            max_depth = d
                cov = _coverage_state(covered, n_samples)
                if cov == "FULL" and cap_hit:
                    cov = "PARTIAL"
                if cov == "UNAVAILABLE" or max_depth is None:
                    f_status: RoadStatus = "HAZARD_DATA_UNAVAILABLE"
                elif policy.flood_enable_impassable_closure and max_depth >= policy.flood_impassable_depth_m:
                    f_status = "HAZARD_IMPACTED"
                    blocked_by_policy = True
                    impassability_note = "Modeled flood screening depth meets the configured closure threshold; not a confirmed real-world road condition."
                    delay_mult = max(delay_mult, policy.flood_caution_delay_multiplier * 2.0)
                elif max_depth >= policy.flood_caution_depth_m:
                    f_status = "EXPOSED_CAUTION"
                    delay_mult = max(delay_mult, policy.flood_caution_delay_multiplier)
                elif cov == "PARTIAL":
                    f_status = "HAZARD_DATA_UNAVAILABLE"
                else:
                    f_status = "PASSABLE_SCREENED"
                findings.append(
                    EvacuationRoadHazardFinding(
                        hazard_type="FLOOD",
                        status=f_status,
                        metric_name="max_estimated_water_depth",
                        metric_value=round(max_depth, 4) if max_depth is not None else None,
                        metric_unit="m",
                        provenance="ESTIMATED" if covered > 0 else "UNAVAILABLE",
                        source_scenario_id=snapshot.flood.scenario_id,
                        sampled_points=n_samples,
                        covered_points=covered,
                        missing_points=n_samples - covered,
                        coverage_state=cov,
                        applied_threshold=(
                            policy.flood_impassable_depth_m
                            if policy.flood_enable_impassable_closure and f_status == "HAZARD_IMPACTED"
                            else policy.flood_caution_depth_m
                        ),
                        threshold_setting=(
                            "flood_impassable_depth_m"
                            if policy.flood_enable_impassable_closure and f_status == "HAZARD_IMPACTED"
                            else "flood_caution_depth_m"
                        ),
                        applied_threshold_unit="m",
                        note=(
                            f"Sampling cap hit ({omitted_segs} segment(s) under-sampled); coverage marked PARTIAL, not PASSABLE_SCREENED."
                            if cap_hit
                            else (
                                "Incomplete flood grid coverage; uncovered points are NOT assumed safe."
                                if cov == "PARTIAL"
                                else (
                                    "Impassable closure disabled by policy; screening caution only."
                                    if not policy.flood_enable_impassable_closure and f_status == "EXPOSED_CAUTION"
                                    else ""
                                )
                            )
                        ),
                    )
                )

        elif snapshot.incident_type == "FIRE":
            if snapshot.fire is None:
                findings.append(
                    EvacuationRoadHazardFinding(
                        hazard_type="FIRE",
                        status="HAZARD_DATA_UNAVAILABLE",
                        metric_name="relative_heat_index",
                        metric_value=None,
                        metric_unit="0-100_relative_index",
                        provenance="UNAVAILABLE",
                        source_scenario_id=snapshot.linked_ref.scenario_id if snapshot.linked_ref else None,
                        sampled_points=n_samples,
                        covered_points=0,
                        missing_points=n_samples,
                        coverage_state="UNAVAILABLE",
                        applied_threshold=policy.fire_heat_caution_index,
                        threshold_setting="fire_heat_caution_index",
                        applied_threshold_unit="0-100_relative_index",
                        note=(snapshot.linked_ref.unavailable_reason if snapshot.linked_ref else None)
                        or "Fire spread/heat grid unavailable.",
                    )
                )
            else:
                covered = 0
                hit_active = False
                max_heat: float | None = None
                for lat, lon in samples:
                    st, h_val, ok = snapshot.fire.sample_fire(lat, lon)
                    if ok and st is not None and h_val is not None:
                        covered += 1
                        if st in (STATE_BURNING, STATE_BURNED):
                            hit_active = True
                        if max_heat is None or h_val > max_heat:
                            max_heat = h_val
                cov = _coverage_state(covered, n_samples)
                if cov == "FULL" and cap_hit:
                    cov = "PARTIAL"
                if cov == "UNAVAILABLE" or max_heat is None:
                    f_status = "HAZARD_DATA_UNAVAILABLE"
                elif hit_active and policy.fire_close_on_active_cell:
                    f_status = "HAZARD_IMPACTED"
                    blocked_by_policy = True
                    impassability_note = "Marked restricted by the configured fire_close_on_active_cell policy."
                    delay_mult = max(delay_mult, policy.fire_severe_delay_multiplier)
                elif max_heat >= policy.fire_heat_severe_index:
                    f_status = "HAZARD_IMPACTED"
                    delay_mult = max(delay_mult, policy.fire_severe_delay_multiplier)
                elif max_heat >= policy.fire_heat_caution_index:
                    f_status = "EXPOSED_CAUTION"
                    delay_mult = max(delay_mult, policy.fire_caution_delay_multiplier)
                elif cov == "PARTIAL":
                    f_status = "HAZARD_DATA_UNAVAILABLE"
                else:
                    f_status = "PASSABLE_SCREENED"
                findings.append(
                    EvacuationRoadHazardFinding(
                        hazard_type="FIRE",
                        status=f_status,
                        metric_name="max_relative_heat_index",
                        metric_value=round(max_heat, 2) if max_heat is not None else None,
                        metric_unit="0-100_relative_index",
                        provenance="SIMULATED" if covered > 0 else "UNAVAILABLE",
                        source_scenario_id=snapshot.fire.scenario_id,
                        sampled_points=n_samples,
                        covered_points=covered,
                        missing_points=n_samples - covered,
                        coverage_state=cov,
                        applied_threshold=(
                            policy.fire_heat_severe_index
                            if max_heat is not None and max_heat >= policy.fire_heat_severe_index
                            else policy.fire_heat_caution_index
                        ),
                        threshold_setting=(
                            "fire_heat_severe_index"
                            if max_heat is not None and max_heat >= policy.fire_heat_severe_index
                            else "fire_heat_caution_index"
                        ),
                        applied_threshold_unit="0-100_relative_index",
                        note=(
                            "Intersects burning/burned screening cell."
                            if hit_active
                            else (
                                "Incomplete fire grid coverage; uncovered points are NOT assumed safe."
                                if cov == "PARTIAL"
                                else "Dimensionless 0–100 screening index (NOT °C or kW/m²)."
                            )
                        ),
                    )
                )

        elif snapshot.incident_type == "EARTHQUAKE":
            if snapshot.earthquake is None:
                findings.append(
                    EvacuationRoadHazardFinding(
                        hazard_type="EARTHQUAKE",
                        status="HAZARD_DATA_UNAVAILABLE",
                        metric_name="relative_shaking_index",
                        metric_value=None,
                        metric_unit="0-100_relative_index",
                        provenance="UNAVAILABLE",
                        source_scenario_id=snapshot.linked_ref.scenario_id if snapshot.linked_ref else None,
                        sampled_points=n_samples,
                        covered_points=0,
                        missing_points=n_samples,
                        coverage_state="UNAVAILABLE",
                        applied_threshold=policy.earthquake_shaking_caution_index,
                        threshold_setting="earthquake_shaking_caution_index",
                        applied_threshold_unit="0-100_relative_index",
                        note=(snapshot.linked_ref.unavailable_reason if snapshot.linked_ref else None)
                        or "Earthquake shaking grid unavailable.",
                    )
                )
            else:
                covered = 0
                max_shake: float | None = None
                for lat, lon in samples:
                    val, ok = snapshot.earthquake.sample_shaking(lat, lon)
                    if ok and val is not None:
                        covered += 1
                        if max_shake is None or val > max_shake:
                            max_shake = val
                cov = _coverage_state(covered, n_samples)
                if cov == "FULL" and cap_hit:
                    cov = "PARTIAL"
                if cov == "UNAVAILABLE" or max_shake is None:
                    f_status = "HAZARD_DATA_UNAVAILABLE"
                elif max_shake >= policy.earthquake_shaking_caution_index:
                    # Caution/delay ONLY — never infer structural/bridge collapse or closure!
                    f_status = "EXPOSED_CAUTION"
                    delay_mult = max(delay_mult, policy.earthquake_caution_delay_multiplier)
                elif cov == "PARTIAL":
                    f_status = "HAZARD_DATA_UNAVAILABLE"
                else:
                    f_status = "PASSABLE_SCREENED"
                findings.append(
                    EvacuationRoadHazardFinding(
                        hazard_type="EARTHQUAKE",
                        status=f_status,
                        metric_name="max_relative_shaking_index",
                        metric_value=round(max_shake, 2) if max_shake is not None else None,
                        metric_unit="0-100_relative_index",
                        provenance="ESTIMATED" if covered > 0 else "UNAVAILABLE",
                        source_scenario_id=snapshot.earthquake.scenario_id,
                        sampled_points=n_samples,
                        covered_points=covered,
                        missing_points=n_samples - covered,
                        coverage_state=cov,
                        applied_threshold=policy.earthquake_shaking_caution_index,
                        threshold_setting="earthquake_shaking_caution_index",
                        applied_threshold_unit="0-100_relative_index",
                        note=(
                            "Relative 0–100 index only — NEVER infers bridge collapse or road closure."
                            if f_status != "HAZARD_DATA_UNAVAILABLE"
                            else "Outside or partially covered by earthquake shaking radius; NOT assumed safe."
                        ),
                    )
                )

        elif snapshot.incident_type == "OTHER" and snapshot.manual is not None:
            # Exact segment-vs-circle / segment-vs-polygon intersection (catches narrow zones & tangency).
            seg_hits = snapshot.manual.intersecting_segment_count(geometry)
            f_status = policy.manual_zone_status if seg_hits > 0 else "PASSABLE_SCREENED"
            if seg_hits > 0:
                delay_mult = max(delay_mult, policy.manual_zone_delay_multiplier)
                if policy.manual_zone_status == "HAZARD_IMPACTED":
                    impassability_note = "HAZARD_IMPACTED from USER_DEFINED manual zone (not a physical hazard measurement; not auto-closed unless manually closed)."
            findings.append(
                EvacuationRoadHazardFinding(
                    hazard_type="OTHER",
                    status=f_status,
                    metric_name="manual_zone_intersecting_segments",
                    metric_value=float(seg_hits),
                    metric_unit="segments",
                    provenance="USER_DEFINED",
                    source_scenario_id=None,
                    sampled_points=n_samples,
                    covered_points=n_samples,
                    missing_points=0,
                    coverage_state="FULL",
                    applied_threshold=1.0,
                    applied_threshold_unit="segments",
                    note="Exact segment-geometry intersection against USER_DEFINED incident zone; no physical hazard measurement fabricated.",
                )
            )

    # Determine aggregate coverage across findings (worst coverage wins).
    if not findings:
        agg_cov: HazardCoverageState = "UNAVAILABLE"
        overall: RoadStatus = "HAZARD_DATA_UNAVAILABLE"
    else:
        cov_states = {f.coverage_state for f in findings}
        if "UNAVAILABLE" in cov_states and cov_states == {"UNAVAILABLE"}:
            agg_cov = "UNAVAILABLE"
        elif "PARTIAL" in cov_states or "UNAVAILABLE" in cov_states:
            agg_cov = "PARTIAL"
        else:
            agg_cov = "FULL"
        overall = max((f.status for f in findings), key=lambda s: _STATUS_SEVERITY[s])

    # Manual closure ALWAYS overrides overall status while keeping independent findings intact.
    if manual_override is not None:
        return EvacuationRoadAssessment(
            edge_id=edge_id,
            road_name=road_name,
            road_class=road_class,
            length_m=round(length_m, 2),
            geometry=geometry,
            overall_status="MANUALLY_CLOSED",
            manual_closure=True,
            manual_closure_reason=manual_override.reason,
            manual_closure_provenance="USER_DEFINED",
            is_blocked_by_policy=True,
            impassability_note="Blocked by explicit USER_DEFINED manual road closure override.",
            sampled_point_count=n_samples,
            original_vertex_count=orig_vertex_count,
            sampling_interval_m=interval_m,
            sample_cap_hit=cap_hit,
            omitted_interpolated_segments=omitted_segs,
            coverage_state=agg_cov,
            delay_multiplier=None,  # blocked edge
            findings=findings,
        )

    return EvacuationRoadAssessment(
        edge_id=edge_id,
        road_name=road_name,
        road_class=road_class,
        length_m=round(length_m, 2),
        geometry=geometry,
        overall_status=overall,
        manual_closure=False,
        is_blocked_by_policy=blocked_by_policy,
        impassability_note=impassability_note,
        sampled_point_count=n_samples,
        original_vertex_count=orig_vertex_count,
        sampling_interval_m=interval_m,
        sample_cap_hit=cap_hit,
        omitted_interpolated_segments=omitted_segs,
        coverage_state=agg_cov,
        delay_multiplier=round(delay_mult, 3) if overall != "HAZARD_DATA_UNAVAILABLE" else None,
        findings=findings,
    )


def _label_threshold_provenance(assessments, policy) -> None:
    """Label each finding from the single policy setting that supplied its threshold."""
    for road in assessments:
        for finding in road.findings:
            source = policy.setting_sources.get(finding.threshold_setting or "")
            finding.threshold_provenance = "USER_DEFINED" if source == "USER_DEFINED" else "SYSTEM_DEFAULT"


def assess_road_graph(
    graph: RoadGraph,
    snapshot: ResolvedIncidentSnapshot | None,
    policy: RoadHazardPolicy,
    manual_closures: dict[str, ManualRoadClosureOverride],
    *,
    edge_ids: list[str] | None = None,
    snapshots: list[ResolvedIncidentSnapshot] | None = None,
) -> tuple[list[EvacuationRoadAssessment], EvacuationAssessmentCoverage, float, list[str]]:
    """Assess all (or selected) directed RoadGraph edges deterministically."""
    active_snaps: list[ResolvedIncidentSnapshot] = (
        list(snapshots) if snapshots is not None else ([snapshot] if snapshot is not None else [])
    )
    # Pick finest sampling interval across all active hazard grids.
    intervals = [choose_sampling_interval_m(sn, policy) for sn in active_snaps]
    interval_m = min(intervals) if intervals else choose_sampling_interval_m(None, policy)
    warnings: list[str] = []
    for sn in active_snaps:
        warnings.extend(sn.warnings)

    all_edge_ids = sorted(graph.edges.keys())
    total_graph_edges = len(all_edge_ids)
    if edge_ids is not None:
        unknown = [eid for eid in edge_ids if eid not in graph.edges]
        if unknown:
            raise ValueError(f"Unknown road edge ID(s): {', '.join(unknown[:5])}")
        target_ids = sorted(set(edge_ids))
    else:
        target_ids = all_edge_ids

    results: list[EvacuationRoadAssessment] = []
    full_c = partial_c = unavail_c = closed_c = passable_c = caution_c = impacted_c = 0
    cap_hits = 0

    for eid in target_ids:
        e = graph.edges[eid]
        item = evaluate_edge_against_snapshot(
            edge_id=eid,
            road_name=e.name or e.road_class,
            road_class=e.road_class,
            length_m=e.length_m,
            geometry=e.geometry,
            snapshot=None,
            snapshots=active_snaps,
            policy=policy,
            interval_m=interval_m,
            manual_override=manual_closures.get(eid),
        )
        results.append(item)
        if item.sample_cap_hit:
            cap_hits += 1
        if item.coverage_state == "FULL":
            full_c += 1
        elif item.coverage_state == "PARTIAL":
            partial_c += 1
        else:
            unavail_c += 1
        if item.overall_status == "MANUALLY_CLOSED":
            closed_c += 1
        elif item.overall_status == "PASSABLE_SCREENED":
            passable_c += 1
        elif item.overall_status == "EXPOSED_CAUTION":
            caution_c += 1
        elif item.overall_status == "HAZARD_IMPACTED":
            impacted_c += 1

    if cap_hits > 0:
        warnings.append(
            f"{cap_hits} road edge(s) reached max_samples_per_edge ({policy.max_samples_per_edge}); sampling interval capped on long segments."
        )

    assessed = len(results)
    unassessed = max(0, total_graph_edges - assessed)
    cov_pct = round((full_c / assessed) * 100.0, 1) if assessed > 0 else 0.0
    cov = EvacuationAssessmentCoverage(
        total_graph_edges=total_graph_edges,
        assessed_edges=assessed,
        returned_edges=assessed,
        unassessed_edges=unassessed,
        fully_covered_edges=full_c,
        partially_covered_edges=partial_c,
        unavailable_edges=unavail_c,
        manually_closed_edges=closed_c,
        passable_screened_edges=passable_c,
        exposed_caution_edges=caution_c,
        hazard_impacted_edges=impacted_c,
        coverage_pct=cov_pct,
    )
    return results, cov, interval_m, warnings


@dataclass
class _EvacSession:
    scenario_id: str
    incident: IncidentConfig | None = None
    additional_incidents: list[IncidentConfig] = field(default_factory=list)
    linked_hazard: LinkedHazardRef | None = None
    linked_hazards: list[LinkedHazardRef] = field(default_factory=list)
    policy: RoadHazardPolicy = field(default_factory=RoadHazardPolicy)
    manual_closures: dict[str, ManualRoadClosureOverride] = field(default_factory=dict)
    assessments: list[EvacuationRoadAssessment] = field(default_factory=list)
    assessed_hazard_fingerprint: str | None = None
    assessed_graph_fingerprint: str | None = None
    coverage: EvacuationAssessmentCoverage = field(default_factory=EvacuationAssessmentCoverage)
    sampling_interval_m: float = 25.0
    warnings: list[str] = field(default_factory=list)
    demand: EvacuationDemandResponse | None = None
    raw_shelter_request: EvacuationSheltersRequest | None = None
    shelters: EvacuationSheltersResponse | None = None
    facility_candidates: list[FacilityCandidateRecord] = field(default_factory=list)
    allocation: AllocationSessionState = field(default_factory=AllocationSessionState)
    assessed_at: str | None = None
    updated_at: str = field(default_factory=_now_iso)


class EvacuationFoundationService:
    """Thread-safe Step 6.5.1 service managing incident links, road closures, and hazard screening."""

    def __init__(
        self,
        settings: Settings,
        manager: DisasterScenarioManager,
        flood_service: FloodScreeningService,
        fire_service: FireScreeningService,
        earthquake_service: EarthquakeScreeningService,
    ) -> None:
        self._settings = settings
        self._manager = manager
        self._flood = flood_service
        self._fire = fire_service
        self._eq = earthquake_service
        self._sessions: dict[str, _EvacSession] = {}
        self._lock = threading.RLock()

    def _ensure_evac_scenario(self, scenario_id: str):
        rec = self._manager.get_scenario(scenario_id)
        if rec.scenario_type != "EVACUATION":
            raise ValueError(f"Scenario '{scenario_id}' is type '{rec.scenario_type}', not 'EVACUATION'.")
        return rec

    def _get_or_create(self, scenario_id: str) -> _EvacSession:
        with self._lock:
            # Existence check under the lock so a deleted scenario's session is never re-created.
            self._ensure_evac_scenario(scenario_id)
            sess = self._sessions.get(scenario_id)
            if sess is None:
                sess = _EvacSession(scenario_id=scenario_id)
                self._sessions[scenario_id] = sess
            return sess

    def _all_incidents(self, sess: _EvacSession) -> list[IncidentConfig]:
        if sess.incident is None:
            return []
        return [sess.incident, *sess.additional_incidents]

    def _resolve_all_snapshots_safe(
        self, scenario_id: str, incidents: list[IncidentConfig]
    ) -> list[ResolvedIncidentSnapshot]:
        """Resolve all configured incidents independently; a deleted link becomes UNAVAILABLE without breaking others."""
        snaps: list[ResolvedIncidentSnapshot] = []
        for inc in incidents:
            try:
                snaps.append(
                    resolve_incident_snapshot(
                        parent_scenario_id=scenario_id,
                        incident=inc,
                        manager=self._manager,
                        flood_service=self._flood,
                        fire_service=self._fire,
                        earthquake_service=self._eq,
                    )
                )
            except ScenarioNotFoundError:
                ref = LinkedHazardRef(
                    scenario_id=inc.linked_scenario_id or "unknown",
                    scenario_type=inc.incident_type,  # type: ignore[arg-type]
                    usable=False,
                    unavailable_reason="Linked hazard scenario was deleted or is no longer available.",
                )
                snaps.append(
                    ResolvedIncidentSnapshot(
                        incident_type=inc.incident_type,
                        linked_ref=ref,
                        warnings=(f"Linked {inc.incident_type} scenario '{inc.linked_scenario_id}' is no longer available.",),
                    )
                )
        return snaps

    def configure(
        self, scenario_id: str, payload: EvacuationConfigureRequest
    ) -> EvacuationDiagnosticsResponse:
        self._ensure_evac_scenario(scenario_id)
        all_inc = [payload.incident, *payload.additional_incidents]
        # Strict validation at configure time (raises 404/400 on bad link).
        snaps = [
            resolve_incident_snapshot(
                parent_scenario_id=scenario_id,
                incident=inc,
                manager=self._manager,
                flood_service=self._flood,
                fire_service=self._fire,
                earthquake_service=self._eq,
            )
            for inc in all_inc
        ]
        with self._lock:
            sess = self._get_or_create(scenario_id)
            # Resolved under the lock, before any change, so a rejection leaves the session intact.
            policy = payload.policy.resolve_resubmission(sess.policy if sess.incident else None)
            sess.incident = payload.incident
            sess.additional_incidents = list(payload.additional_incidents)
            sess.policy = policy
            sess.linked_hazards = [s.linked_ref for s in snaps if s.linked_ref is not None]
            sess.linked_hazard = sess.linked_hazards[0] if sess.linked_hazards else None
            intervals = [choose_sampling_interval_m(s, policy) for s in snaps]
            sess.sampling_interval_m = min(intervals) if intervals else choose_sampling_interval_m(None, policy)
            sess.warnings = [w for s in snaps for w in s.warnings]
            # Invalidate/clear stale derived road assessments & allocation; shelters refresh live on GET.
            sess.assessments = []
            sess.coverage = EvacuationAssessmentCoverage()
            sess.assessed_at = None
            self._invalidate_allocation_locked(sess, "Incident configuration or hazard policy changed.")
            sess.updated_at = _now_iso()
        return self.get_diagnostics(scenario_id, graph=None)

    def update_closures(
        self, scenario_id: str, payload: EvacuationClosuresRequest, graph: RoadGraph | None
    ) -> EvacuationRoadAssessmentResponse:
        self._ensure_evac_scenario(scenario_id)
        if graph is None or not graph.edges:
            raise ValueError("No active road graph built. Build the road network before managing closures.")
        unknown = [eid for eid in payload.edge_ids if eid not in graph.edges]
        if unknown:
            raise ValueError(f"Unknown road edge ID(s) not in active graph: {', '.join(unknown[:5])}")

        with self._lock:
            sess = self._get_or_create(scenario_id)
            if payload.action == "replace":
                if len(set(payload.edge_ids)) > sess.policy.max_manual_closures:
                    raise ValueError(
                        f"Manual closures ({len(set(payload.edge_ids))}) exceed limit ({sess.policy.max_manual_closures})."
                    )
                sess.manual_closures = {
                    eid: ManualRoadClosureOverride(edge_id=eid, reason=payload.reason)
                    for eid in sorted(set(payload.edge_ids))
                }
            elif payload.action == "close":
                merged = set(sess.manual_closures.keys()) | set(payload.edge_ids)
                if len(merged) > sess.policy.max_manual_closures:
                    raise ValueError(
                        f"Manual closures ({len(merged)}) exceed limit ({sess.policy.max_manual_closures})."
                    )
                for eid in payload.edge_ids:
                    sess.manual_closures[eid] = ManualRoadClosureOverride(edge_id=eid, reason=payload.reason)
            else:  # reopen — removes ONLY manual override; preserves hazard findings!
                for eid in payload.edge_ids:
                    sess.manual_closures.pop(eid, None)

            # Recompute statuses cleanly against all active hazard snapshots without touching source hazards.
            snaps = self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            sess.linked_hazards = [s.linked_ref for s in snaps if s.linked_ref is not None]
            sess.linked_hazard = sess.linked_hazards[0] if sess.linked_hazards else None
            results, cov, interval_m, warnings = assess_road_graph(
                graph, None, sess.policy, sess.manual_closures, snapshots=snaps
            )
            _label_threshold_provenance(results, sess.policy)
            sess.assessments = results
            sess.assessed_hazard_fingerprint = compute_hazard_revision_fingerprint(snaps)
            sess.assessed_graph_fingerprint = compute_graph_fingerprint(graph)
            sess.coverage = cov
            sess.sampling_interval_m = interval_m
            sess.warnings = warnings
            sess.assessed_at = _now_iso()
            sess.updated_at = sess.assessed_at
            self._invalidate_allocation_locked(sess, "Manual road closures changed.")
        return self.get_roads(scenario_id, graph=graph)

    def assess_roads(
        self,
        scenario_id: str,
        graph: RoadGraph | None,
        payload: EvacuationAssessRoadsRequest | None = None,
    ) -> EvacuationRoadAssessmentResponse:
        self._ensure_evac_scenario(scenario_id)
        if graph is None or not graph.edges:
            raise ValueError("No active road graph built. Build the road network before assessing roads.")
        req = payload or EvacuationAssessRoadsRequest()

        with self._lock:
            sess = self._get_or_create(scenario_id)
            snaps = self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            sess.linked_hazards = [s.linked_ref for s in snaps if s.linked_ref is not None]
            sess.linked_hazard = sess.linked_hazards[0] if sess.linked_hazards else None
            results, cov, interval_m, warnings = assess_road_graph(
                graph, None, sess.policy, sess.manual_closures, edge_ids=req.edge_ids, snapshots=snaps
            )
            if req.nearby_exposed_building_ids:
                warnings.append(
                    f"Ignored {len(req.nearby_exposed_building_ids)} nearby exposed building ID(s) for road closure: "
                    "nearby exposed buildings never automatically close roads."
                )
            _label_threshold_provenance(results, sess.policy)
            sess.assessments = results
            sess.assessed_hazard_fingerprint = compute_hazard_revision_fingerprint(snaps)
            sess.assessed_graph_fingerprint = compute_graph_fingerprint(graph)
            sess.coverage = cov
            sess.sampling_interval_m = interval_m
            sess.warnings = warnings
            sess.assessed_at = _now_iso()
            sess.updated_at = sess.assessed_at
            self._invalidate_allocation_locked(sess, "Road hazard assessments recomputed.")
        return self.get_roads(scenario_id, max_edges=req.max_returned_edges, graph=graph)

    def get_roads(
        self,
        scenario_id: str,
        *,
        status_filter: RoadStatus | None = None,
        max_edges: int = 250,
        graph: RoadGraph | None = None,
    ) -> EvacuationRoadAssessmentResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            filtered = (
                [r for r in sess.assessments if r.overall_status == status_filter]
                if status_filter is not None
                else list(sess.assessments)
            )
            cap = max(1, min(2000, max_edges))
            returned = filtered[:cap]
            cov = sess.coverage.model_copy(update={"returned_edges": len(returned)})
            stale_reason = self._assessment_stale_reason_locked(sess, scenario_id, graph)
            return EvacuationRoadAssessmentResponse(
                scenario_id=scenario_id,
                effective_policy=sess.policy,
                flood_closure_source=(
                    sess.policy.flood_closure_source
                ),
                stale=stale_reason is not None,
                stale_reason=stale_reason,
                incident_type=sess.incident.incident_type if sess.incident else None,
                linked_hazard=sess.linked_hazard,
                linked_hazards=list(sess.linked_hazards),
                sampling_interval_m=sess.sampling_interval_m,
                coverage=cov,
                truncated_response=len(filtered) > len(returned),
                roads=returned,
                manual_closures=list(sess.manual_closures.values()),
                warnings=list(sess.warnings),
                assessed_at=sess.assessed_at,
            )

    def get_diagnostics(
        self, scenario_id: str, *, graph: RoadGraph | None = None
    ) -> EvacuationDiagnosticsResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            missing: list[str] = []
            if sess.incident is None:
                missing.append("Incident configuration not set.")
            elif sess.linked_hazard is not None and not sess.linked_hazard.usable:
                missing.append(sess.linked_hazard.unavailable_reason or "Linked hazard output unavailable.")
            if graph is None or not graph.edges:
                if sess.coverage.total_graph_edges == 0:
                    missing.append("Active vehicular road graph not built in Traffic module.")
            stale_reason = self._assessment_stale_reason_locked(sess, scenario_id, graph)
            return EvacuationDiagnosticsResponse(
                scenario_id=scenario_id,
                road_assessments_stale=stale_reason is not None,
                stale_reason=stale_reason,
                framework_only=True,
                incident=sess.incident,
                additional_incidents=list(sess.additional_incidents),
                linked_hazard=sess.linked_hazard,
                linked_hazards=list(sess.linked_hazards),
                policy=sess.policy,
                road_graph_available=bool(graph and graph.edges) or sess.coverage.total_graph_edges > 0,
                road_graph_edge_count=len(graph.edges) if (graph and graph.edges) else sess.coverage.total_graph_edges,
                coverage=sess.coverage,
                manual_closure_count=len(sess.manual_closures),
                hazard_grid_complete=bool(sess.linked_hazard and sess.linked_hazard.grid_complete),
                missing_inputs=missing,
                warnings=list(sess.warnings),
                limitations=list(_STATIC_LIMITATIONS),
                updated_at=sess.updated_at,
            )

    def set_demand(
        self, scenario_id: str, payload: EvacuationDemandRequest
    ) -> EvacuationDemandResponse:
        self._ensure_evac_scenario(scenario_id)
        now = _now_iso()
        resp = build_demand_records(scenario_id, payload, now)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            sess.demand = resp
            self._invalidate_allocation_locked(sess, "Demand zones or cohorts changed.")
            sess.updated_at = now
        return resp

    def get_demand(self, scenario_id: str) -> EvacuationDemandResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            if sess.demand is not None:
                return sess.demand
            return EvacuationDemandResponse(scenario_id=scenario_id, updated_at=sess.updated_at)

    def set_shelters(
        self,
        scenario_id: str,
        payload: EvacuationSheltersRequest,
        graph: RoadGraph | None,
    ) -> EvacuationSheltersResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            snaps = self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            sess.linked_hazards = [s.linked_ref for s in snaps if s.linked_ref is not None]
            sess.linked_hazard = sess.linked_hazards[0] if sess.linked_hazards else None
            now = _now_iso()
            resp, candidates = build_shelter_records(
                scenario_id,
                payload,
                graph,
                None,
                sess.policy,
                now,
                snapshots=snaps,
                refreshed=False,
                refresh_note="Derived hazard screening and road snapping computed at submission.",
            )
            sess.raw_shelter_request = payload.model_copy(deep=True)
            sess.shelters = resp
            sess.facility_candidates = candidates
            self._invalidate_allocation_locked(sess, "Shelters or facility candidates changed.")
            sess.updated_at = now
            return resp

    def get_shelters(
        self, scenario_id: str, *, graph: RoadGraph | None = None
    ) -> EvacuationSheltersResponse:
        """Return shelters with derived hazard screening & snapping ALWAYS revalidated live."""
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            if sess.raw_shelter_request is None:
                return EvacuationSheltersResponse(scenario_id=scenario_id, updated_at=sess.updated_at)
            snaps = self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            sess.linked_hazards = [s.linked_ref for s in snaps if s.linked_ref is not None]
            sess.linked_hazard = sess.linked_hazards[0] if sess.linked_hazards else None
            now = _now_iso()
            resp, _ = build_shelter_records(
                scenario_id,
                sess.raw_shelter_request,
                graph,
                None,
                sess.policy,
                now,
                snapshots=snaps,
                refreshed=True,
                refresh_note="Derived hazard findings, snapping, and eligibility revalidated live from current incident & road graph state.",
            )
            sess.shelters = resp
            return resp

    def get_facility_candidates(
        self, scenario_id: str, *, max_items: int = MAX_FACILITY_CANDIDATES
    ) -> EvacuationFacilityCandidatesResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            cands = list(sess.facility_candidates)
            if not cands:
                return EvacuationFacilityCandidatesResponse(
                    scenario_id=scenario_id,
                    total_candidates=0,
                    returned_candidates=0,
                    truncated=False,
                    candidates=[],
                    message=EMPTY_FACILITIES_MESSAGE,
                )
            cap = max(1, min(MAX_FACILITY_CANDIDATES, max_items))
            returned = cands[:cap]
            return EvacuationFacilityCandidatesResponse(
                scenario_id=scenario_id,
                total_candidates=len(cands),
                returned_candidates=len(returned),
                truncated=len(cands) > len(returned),
                candidates=returned,
                message="Mapped facilities listed as UNAPPROVED_CANDIDATE (not approved emergency shelters).",
            )

    def snap_coordinate(
        self, scenario_id: str, payload: SnapRequest, graph: RoadGraph | None
    ) -> SnapResult:
        self._ensure_evac_scenario(scenario_id)
        return snap_coord_to_graph(
            graph, payload.lat, payload.lon, max_snap_distance_m=payload.max_snap_distance_m
        )

    def _assessment_stale_reason_locked(
        self, sess: _EvacSession, scenario_id: str, graph: RoadGraph | None
    ) -> str | None:
        if not sess.assessments:
            return None
        snaps = self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
        if compute_hazard_revision_fingerprint(snaps) != sess.assessed_hazard_fingerprint:
            return "Linked hazard data changed since road assessment."
        if graph is not None and compute_graph_fingerprint(graph) != sess.assessed_graph_fingerprint:
            return "Road graph changed since road assessment."
        return None

    def invalidate_scenario_allocation(self, scenario_id: str, reason: str) -> None:
        with self._lock:
            sess = self._sessions.get(scenario_id)
            if sess is not None:
                self._invalidate_allocation_locked(sess, reason)

    def _invalidate_allocation_locked(self, sess: _EvacSession, reason: str) -> None:
        sess.allocation.result = None
        sess.allocation.routes = []
        sess.allocation.graph_fingerprint = None
        sess.allocation.hazard_fingerprint = None
        sess.allocation.linked_hazard_ids = ()
        sess.allocation.invalidation_reason = reason
        if sess.allocation.diagnostics is not None:
            sess.allocation.diagnostics = sess.allocation.diagnostics.model_copy(
                update={
                    "status": "EMPTY",
                    "stale_or_invalidated": True,
                    "invalidation_reason": reason,
                }
            )

    def _check_allocation_fresh_locked(
        self, sess: _EvacSession, scenario_id: str, graph: RoadGraph | None
    ) -> None:
        if sess.allocation.result is None:
            return
        cur_fp = compute_graph_fingerprint(graph)
        if cur_fp != sess.allocation.graph_fingerprint:
            self._invalidate_allocation_locked(sess, "Active road graph changed since allocation was computed.")
            return
        if sess.allocation.hazard_fingerprint is not None:
            snaps = self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            cur_hfp = compute_hazard_revision_fingerprint(snaps)
            if cur_hfp != sess.allocation.hazard_fingerprint:
                missing_ids = [
                    s.linked_ref.scenario_id
                    for s in snaps
                    if s.linked_ref is not None
                    and not s.linked_ref.usable
                    and "deleted" in (s.linked_ref.unavailable_reason or "").lower()
                ]
                if missing_ids:
                    reason = (
                        f"Linked hazard scenario(s) deleted or unavailable since allocation was computed: "
                        f"{', '.join(missing_ids)}."
                    )
                else:
                    reason = "Linked hazard scenario data, revision, or availability changed since allocation was computed."
                # Update live ref metadata without mutating any surviving hazard scenario.
                sess.linked_hazards = [s.linked_ref for s in snaps if s.linked_ref is not None]
                sess.linked_hazard = sess.linked_hazards[0] if sess.linked_hazards else None
                self._invalidate_allocation_locked(sess, reason)

    def validate_allocation(
        self,
        scenario_id: str,
        graph: RoadGraph | None,
        policy: AllocationPolicy | None = None,
    ) -> AllocationValidationResponse:
        rec = self._ensure_evac_scenario(scenario_id)
        eff_policy = policy or AllocationPolicy()
        with self._lock:
            sess = self._get_or_create(scenario_id)
            # Revalidate shelters live before checking eligibility
            shelters = self.get_shelters(scenario_id, graph=graph) if sess.raw_shelter_request is not None else None
            return validate_allocation_inputs(
                scenario_id=scenario_id,
                scenario_city=rec.location_name,
                graph=graph,
                demand=sess.demand,
                shelters=shelters,
                assessments=sess.assessments,
                policy=eff_policy,
                has_configured_incident=sess.incident is not None,
            )

    def run_allocation(
        self,
        scenario_id: str,
        graph: RoadGraph | None,
        payload: AllocationRunRequest | None = None,
    ) -> AllocationResultResponse:
        rec = self._ensure_evac_scenario(scenario_id)
        req = payload or AllocationRunRequest()
        with self._lock:
            sess = self._get_or_create(scenario_id)
            h_start = compute_hazard_revision_fingerprint(
                self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            )
            # Always refresh shelters and validate inputs live before allocating.
            shelters = self.get_shelters(scenario_id, graph=graph) if sess.raw_shelter_request is not None else None
            val = validate_allocation_inputs(
                scenario_id=scenario_id,
                scenario_city=rec.location_name,
                graph=graph,
                demand=sess.demand,
                shelters=shelters,
                assessments=sess.assessments,
                policy=req.policy,
                has_configured_incident=sess.incident is not None,
            )
            if not val.can_run:
                errs = "; ".join(i.message for i in val.issues if i.severity == "ERROR")
                raise ValueError(f"Allocation validation failed: {errs}")
            assert graph is not None and sess.demand is not None and shelters is not None
            # Capture fresh read-only hazard revision snapshot at run time (lock order: evac -> source).
            snaps = self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            hfp = compute_hazard_revision_fingerprint(snaps)
            if sess.assessments and (
                sess.assessed_hazard_fingerprint != hfp
                or sess.assessed_graph_fingerprint != compute_graph_fingerprint(graph)
            ):
                self._invalidate_allocation_locked(sess, "Road assessments are out of date.")
                raise ValueError(
                    "Road assessments are out of date (hazard data or road graph changed). Re-run road assessment."
                )
            linked_ids = tuple(s.linked_ref.scenario_id for s in snaps if s.linked_ref is not None)
            res, routes, diag = execute_allocation(
                scenario_id=scenario_id,
                scenario_city=rec.location_name,
                graph=graph,
                demand=sess.demand,
                shelters=shelters,
                assessments=sess.assessments,
                policy=req.policy,
                validation=val,
                road_policy=sess.policy,
            )
            h_end = compute_hazard_revision_fingerprint(
                self._resolve_all_snapshots_safe(scenario_id, self._all_incidents(sess))
            )
            if not (h_start == hfp == h_end):
                self._invalidate_allocation_locked(sess, "Hazard data changed during allocation.")
                raise ValueError("Hazard data changed during allocation; result discarded. Re-run road assessment.")
            sess.allocation.result = res
            sess.allocation.routes = routes
            sess.allocation.diagnostics = diag
            sess.allocation.graph_fingerprint = res.graph_fingerprint
            sess.allocation.hazard_fingerprint = hfp
            sess.allocation.linked_hazard_ids = linked_ids
            sess.allocation.invalidation_reason = None
            sess.updated_at = res.computed_at or _now_iso()
            return res

    def get_allocation(
        self, scenario_id: str, *, graph: RoadGraph | None = None
    ) -> AllocationResultResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            self._check_allocation_fresh_locked(sess, scenario_id, graph)
            if sess.allocation.result is not None:
                return sess.allocation.result
            return AllocationResultResponse(
                scenario_id=scenario_id,
                status="EMPTY",
                warnings=[sess.allocation.invalidation_reason] if sess.allocation.invalidation_reason else [],
            )

    def get_allocation_routes(
        self,
        scenario_id: str,
        *,
        graph: RoadGraph | None = None,
        max_routes: int = 500,
    ) -> AllocationRoutesResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            self._check_allocation_fresh_locked(sess, scenario_id, graph)
            if sess.allocation.result is None:
                return AllocationRoutesResponse(scenario_id=scenario_id, status="EMPTY")
            cap = max(1, min(2000, max_routes))
            all_r = list(sess.allocation.routes)
            returned = all_r[:cap]
            return AllocationRoutesResponse(
                scenario_id=scenario_id,
                status=sess.allocation.result.status,
                total_routes=len(all_r),
                returned_routes=len(returned),
                truncated=len(all_r) > len(returned),
                routes=returned,
            )

    def get_allocation_diagnostics(
        self, scenario_id: str, *, graph: RoadGraph | None = None
    ) -> AllocationDiagnosticsResponse:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            self._check_allocation_fresh_locked(sess, scenario_id, graph)
            if sess.allocation.diagnostics is not None:
                return sess.allocation.diagnostics
            return AllocationDiagnosticsResponse(
                scenario_id=scenario_id,
                status="EMPTY",
                stale_or_invalidated=sess.allocation.invalidation_reason is not None,
                invalidation_reason=sess.allocation.invalidation_reason,
            )

    def clear_allocation(self, scenario_id: str) -> None:
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            sess.allocation = AllocationSessionState()

    # ---- read-only access for the Step 6.5.4 simulation ----
    def ensure_scenario(self, scenario_id: str) -> None:
        self._ensure_evac_scenario(scenario_id)

    def simulation_stale_reason(
        self, scenario_id: str, graph: RoadGraph | None, token: object
    ) -> str | None:
        """Why the allocation identified by `token` is no longer current, or None."""
        with self._lock:
            sess = self._sessions.get(scenario_id)
            if sess is None:
                return "Evacuation session was cleared."
            self._check_allocation_fresh_locked(sess, scenario_id, graph)
            if sess.allocation.result is not token:
                return sess.allocation.invalidation_reason or "Allocation was replaced or cleared."
            return None

    def simulation_inputs(self, scenario_id: str, graph: RoadGraph | None, *, max_vehicles: int):
        """Copy the current allocation: (inputs, token, summary, outcomes, warnings)."""
        self._ensure_evac_scenario(scenario_id)
        with self._lock:
            sess = self._get_or_create(scenario_id)
            self._check_allocation_fresh_locked(sess, scenario_id, graph)
            result = sess.allocation.result
            if result is None or graph is None or sess.demand is None or sess.shelters is None:
                why = sess.allocation.invalidation_reason
                raise ValueError("No current allocation. Run road assessment and allocation first."
                                 + (f" ({why})" if why else ""))
            summary = result.summary
            if summary.allocated_vehicles == 0:
                raise ValueError("The allocation assigns no vehicles; there is nothing to simulate.")
            if summary.allocated_vehicles > max_vehicles:
                raise ResourceLimitError(
                    f"Allocation has {summary.allocated_vehicles} vehicles; the limit is {max_vehicles}."
                )
            records = sess.allocation.routes
            if sum(len(r.edge_ids) for r in records) > MAX_SIM_ROUTE_SEGMENTS:
                raise ResourceLimitError("Total route length exceeds the simulation segment limit.")

            blocked, delays, _, _ = build_edge_restriction_table(
                graph, {a.edge_id: a for a in sess.assessments}, result.policy,
                road_policy=result.road_policy,
            )
            edges: dict[str, EdgeSpec] = {}
            routes: list[RoutePlan] = []
            for record in records:
                routes.append(_route_plan(record, graph, delays, edges))

            schedules: dict[tuple[str, str | None], tuple] = {}
            totals: dict[tuple[str, str | None], int] = {}
            car_totals: dict[tuple[str, str | None], int] = {}
            for zone in sess.demand.zones:
                for c in zone.cohorts or [zone]:
                    key = (zone.zone_id, c.cohort_id if zone.cohorts else None)
                    schedules[key] = tuple(
                        (b["t_start_s"], b["t_end_s"], b["fraction"]) for b in c.release_schedule
                    )
                    # Same whole-number conversions as the allocator.
                    totals[key] = car_totals[key] = 0
                    if c.demand_mode == "persons":
                        totals[key] = c.person_count or 0
                        car_totals[key] = math.ceil(totals[key] / Fraction(str(float(c.persons_per_vehicle))))
                    elif c.demand_mode == "vehicles":
                        car_totals[key] = (c.converted_vehicles if zone.cohorts else c.vehicle_count) or 0
                        totals[key] = math.ceil(Fraction(str(float(c.persons_per_vehicle))) * car_totals[key])

            inputs = SimulationInputs(
                routes=tuple(routes),
                edges=edges,
                blocked_edges=frozenset(blocked),
                release_schedules=schedules,
                shelters={u.shelter_id: (u.name, u.capacity_persons) for u in result.shelter_usage},
                cohort_persons=totals,
                cohort_vehicles=car_totals,
            )
            return inputs, result, summary, list(result.outcomes), list(result.warnings)

    def cleanup_scenario(self, scenario_id: str) -> None:
        with self._lock:
            self._sessions.pop(scenario_id, None)


def _route_plan(record, graph: RoadGraph, delays: dict[str, float], edges: dict) -> RoutePlan:
    """Turn an allocation route into directed segments, copying the edges it uses."""
    ids = record.edge_ids
    segments: list[Segment] = []
    for i, eid in enumerate(ids):
        e = graph.edges[eid]
        start_t, end_t, length = 0.0, 1.0, e.length_m
        if i == 0 and record.origin_edge_id == eid:
            start_t, length = record.origin_edge_t, record.partial_origin_distance_m
        if i == len(ids) - 1 and record.destination_edge_id == eid:
            end_t = record.destination_edge_t
            # A single-edge route runs from the origin point straight to the destination point.
            length = record.distance_m if len(ids) == 1 else record.partial_destination_distance_m
        _, _, seconds = edge_segment_cost(
            graph, eid, length, cost_mode="travel_time", delay_multipliers=delays
        )
        segments.append(Segment(eid, start_t, end_t, length, seconds))
        edges[eid] = EdgeSpec(
            edge_id=eid, from_node=e.from_node, to_node=e.to_node,
            geometry=tuple(tuple(p) for p in e.geometry), length_m=e.length_m, lanes=e.lanes,
            speed_limit_kph=e.speed_limit_kph, capacity_vph=e.capacity_vph,
            speed_status=e.speed_limit_status, lanes_status=e.lanes_status,
        )
    # Guards the partial-edge bookkeeping above against the allocator's own total.
    if abs(sum(s.length_m for s in segments) - record.distance_m) > 0.5 + 0.01 * len(segments):
        raise RuntimeError(f"Segment lengths of route {record.route_id} do not match its distance.")
    return RoutePlan(
        route_id=record.route_id, zone_id=record.zone_id, cohort_id=record.cohort_id,
        shelter_id=record.shelter_id, segments=tuple(segments),
        persons=record.allocated_persons, vehicles=record.allocated_vehicles,
    )


_GLOBAL_EVAC_SERVICE: EvacuationFoundationService | None = None
_EVAC_LOCK = threading.Lock()


def get_evacuation_service(
    settings: Settings,
    manager: DisasterScenarioManager,
    flood_service: FloodScreeningService,
    fire_service: FireScreeningService,
    earthquake_service: EarthquakeScreeningService,
) -> EvacuationFoundationService:
    global _GLOBAL_EVAC_SERVICE
    with _EVAC_LOCK:
        if _GLOBAL_EVAC_SERVICE is None:
            _GLOBAL_EVAC_SERVICE = EvacuationFoundationService(
                settings, manager, flood_service, fire_service, earthquake_service
            )
        return _GLOBAL_EVAC_SERVICE
