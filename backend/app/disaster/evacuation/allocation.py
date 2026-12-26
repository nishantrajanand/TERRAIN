"""Coordinator for Step 6.5.3 evacuation route allocation (validation, execution, invalidation)."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.disaster.evacuation.allocation_capacity import run_capacity_allocation
from app.disaster.evacuation.allocation_routing import (
    ReverseDijkstraResult,
    SnapAccess,
    build_edge_restriction_table,
    compute_graph_fingerprint,
    resolve_snap_access_candidates,
    reverse_dijkstra_from_shelter,
)
from app.disaster.evacuation.allocation_schemas import (
    ALLOCATION_DISCLAIMER,
    AllocationDiagnosticsResponse,
    AllocationPolicy,
    AllocationResultResponse,
    AllocationRoutesResponse,
    AllocationValidationIssue,
    AllocationValidationResponse,
)
from app.disaster.evacuation.demand import EvacuationDemandResponse
from app.disaster.evacuation.incident import ResolvedIncidentSnapshot
from app.disaster.evacuation.schemas import EvacuationRoadAssessment, RoadHazardPolicy
from app.disaster.evacuation.shelters import EvacuationSheltersResponse, ShelterRecord
from app.traffic.road_graph import RoadGraph

_ALLOC_LIMITATIONS = [
    "Greedy deterministic allocation ranks shelters by (route_cost, shelter_id) — NOT guaranteed globally optimal.",
    "Routes use the vehicular RoadGraph only (excludes footpaths/steps/pedestrian bridges).",
    "Estimated travel times use OSM maxspeed tags or documented class defaults (no live congestion coupling in Step 6.5.3).",
    "Only whole vehicles are assigned to a shelter; seats may stay empty rather than splitting one vehicle.",
    "Screening routes do NOT guarantee physical passability or official emergency access.",
]


def compute_hazard_revision_fingerprint(snapshots: list[ResolvedIncidentSnapshot]) -> str:
    """Deterministic SHA-256 digest of linked hazard existence, revision metadata, and grid outputs."""
    entries: list[dict] = []
    for sn in snapshots:
        ref = sn.linked_ref
        item: dict = {
            "incident_type": sn.incident_type,
            "linked_ref": None
            if ref is None
            else {
                "scenario_id": ref.scenario_id,
                "scenario_type": ref.scenario_type,
                "lifecycle_status": ref.lifecycle_status,
                "model_version": ref.model_version,
                "output_updated_at": ref.output_updated_at,
                "sim_time_s": round(float(ref.sim_time_s), 6) if ref.sim_time_s is not None else None,
                "grid_complete": bool(ref.grid_complete),
                "usable": bool(ref.usable),
                "config_digest": ref.config_digest,
                "unavailable_reason": ref.unavailable_reason,
            },
        }
        if sn.flood is not None:
            fg = hashlib.sha256()
            fg.update(
                json.dumps(
                    {
                        "m": [sn.flood.model_version, sn.flood.cell_height_m, sn.flood.cell_width_m, sn.flood.complete],
                        "r": sn.flood.rows,
                        "c": sn.flood.cols,
                        "b": [sn.flood.south, sn.flood.west, sn.flood.north, sn.flood.east],
                        "d": [round(float(x), 6) for x in sn.flood.depths],
                        "e": [None if x is None else round(float(x), 3) for x in sn.flood.elevations],
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            item["flood_digest"] = fg.hexdigest()[:24]
        if sn.fire is not None:
            fig = hashlib.sha256()
            fig.update(
                json.dumps(
                    {
                        "m": [sn.fire.model_version, sn.fire.cell_height_m, sn.fire.cell_width_m, sn.fire.complete],
                        "r": sn.fire.rows,
                        "c": sn.fire.cols,
                        "b": [sn.fire.south, sn.fire.west, sn.fire.north, sn.fire.east],
                        "s": [int(x) for x in sn.fire.states],
                        "h": [round(float(x), 4) for x in sn.fire.heat_indices],
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            item["fire_digest"] = fig.hexdigest()[:24]
        if sn.earthquake is not None:
            eqg = hashlib.sha256()
            eqg.update(
                json.dumps(
                    {
                        "m": [sn.earthquake.model_version, sn.earthquake.cell_height_m, sn.earthquake.cell_width_m, sn.earthquake.complete],
                        "r": sn.earthquake.rows,
                        "c": sn.earthquake.cols,
                        "b": [sn.earthquake.south, sn.earthquake.west, sn.earthquake.north, sn.earthquake.east],
                        "cells": [[r, c, round(float(v), 4)] for (r, c), v in sorted(sn.earthquake.cell_index.items())],
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            item["earthquake_digest"] = eqg.hexdigest()[:24]
        if sn.manual is not None:
            item["manual"] = {
                "circle": None
                if sn.manual.circle is None
                else {
                    "lat": round(float(sn.manual.circle.center_lat), 7),
                    "lon": round(float(sn.manual.circle.center_lon), 7),
                    "radius_m": round(float(sn.manual.circle.radius_m), 4),
                },
                "polygon": None
                if sn.manual.polygon_ring is None
                else [[round(float(x), 7), round(float(y), 7)] for x, y in sn.manual.polygon_ring],
            }
        entries.append(item)
    canonical = json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class AllocationSessionState:
    result: AllocationResultResponse | None = None
    routes: list = field(default_factory=list)
    diagnostics: AllocationDiagnosticsResponse | None = None
    graph_fingerprint: str | None = None
    hazard_fingerprint: str | None = None
    linked_hazard_ids: tuple[str, ...] = ()
    invalidation_reason: str | None = None


def validate_allocation_inputs(
    *,
    scenario_id: str,
    scenario_city: str,
    graph: RoadGraph | None,
    demand: EvacuationDemandResponse | None,
    shelters: EvacuationSheltersResponse | None,
    assessments: list[EvacuationRoadAssessment],
    policy: AllocationPolicy,
    has_configured_incident: bool,
) -> AllocationValidationResponse:
    issues: list[AllocationValidationIssue] = []
    fp = compute_graph_fingerprint(graph)

    if graph is None or not graph.edges:
        issues.append(
            AllocationValidationIssue(
                severity="ERROR",
                code="ROAD_GRAPH_MISSING",
                field="road_graph",
                message="Active vehicular road graph is missing or empty.",
            )
        )
    elif graph.location_name and graph.location_name.strip().lower() != scenario_city.strip().lower():
        issues.append(
            AllocationValidationIssue(
                severity="ERROR",
                code="CITY_MISMATCH",
                field="road_graph.location_name",
                message=f"Road graph city '{graph.location_name}' does not match evacuation scenario city '{scenario_city}'.",
            )
        )

    zone_cnt = demand.zone_count if demand else 0
    cohort_cnt = demand.cohort_count if demand else 0
    if demand is None or zone_cnt == 0:
        issues.append(
            AllocationValidationIssue(
                severity="ERROR",
                code="DEMAND_MISSING",
                field="demand.zones",
                message="No demand zones registered for this evacuation scenario.",
            )
        )
    else:
        if zone_cnt > policy.max_demand_zones:
            issues.append(
                AllocationValidationIssue(
                    severity="ERROR",
                    code="DEMAND_ZONE_LIMIT",
                    field="demand.zones",
                    message=f"Demand zone count ({zone_cnt}) exceeds policy max_demand_zones ({policy.max_demand_zones}).",
                )
            )
        if cohort_cnt > policy.max_cohorts:
            issues.append(
                AllocationValidationIssue(
                    severity="ERROR",
                    code="DEMAND_COHORT_LIMIT",
                    field="demand.cohorts",
                    message=f"Cohort count ({cohort_cnt}) exceeds policy max_cohorts ({policy.max_cohorts}).",
                )
            )
        if demand.zones_with_unavailable_demand > 0:
            issues.append(
                AllocationValidationIssue(
                    severity="WARNING",
                    code="DEMAND_PARTIALLY_UNAVAILABLE",
                    field="demand",
                    message=f"{demand.zones_with_unavailable_demand} zone(s) include UNAVAILABLE demand (never treated as zero).",
                )
            )

    eligible: list[ShelterRecord] = []
    if shelters is None or shelters.shelter_count == 0:
        issues.append(
            AllocationValidationIssue(
                severity="ERROR",
                code="SHELTERS_MISSING",
                field="shelters",
                message="No shelters registered for this evacuation scenario.",
            )
        )
    else:
        eligible = [s for s in shelters.shelters if s.eligible_for_capacity_assignment]
        if len(eligible) > policy.max_eligible_shelters:
            issues.append(
                AllocationValidationIssue(
                    severity="ERROR",
                    code="SHELTER_LIMIT",
                    field="shelters",
                    message=f"Eligible shelter count ({len(eligible)}) exceeds policy max_eligible_shelters ({policy.max_eligible_shelters}).",
                )
            )
        if not eligible:
            issues.append(
                AllocationValidationIssue(
                    severity="WARNING",
                    code="NO_ELIGIBLE_SHELTER",
                    field="shelters",
                    message="Zero shelters are strictly eligible (approved, OPEN, positive known capacity, complete snap, verified NOT_EXPOSED_SCREENED). Demand will be preserved as unallocated.",
                )
            )

    if not has_configured_incident:
        issues.append(
            AllocationValidationIssue(
                severity="WARNING",
                code="INCIDENT_NOT_CONFIGURED",
                field="incident",
                message="No hazard incident configured; shelters stay NOT_ASSESSED and ineligible.",
            )
        )
    if graph is not None and graph.edges and not assessments:
        issues.append(
            AllocationValidationIssue(
                severity="WARNING",
                code="ROAD_ASSESSMENTS_MISSING",
                field="road_assessments",
                message=f"Road hazard assessments not run yet; missing_hazard_policy='{policy.missing_hazard_policy}' will govern unassessed edges.",
            )
        )

    has_error = any(i.severity == "ERROR" for i in issues)
    return AllocationValidationResponse(
        scenario_id=scenario_id,
        valid=not has_error,
        can_run=not has_error,
        graph_fingerprint=fp,
        eligible_shelter_count=len(eligible),
        demand_zone_count=zone_cnt,
        cohort_count=cohort_cnt,
        road_graph_edges=len(graph.edges) if (graph and graph.edges) else 0,
        issues=issues,
        disclaimer=ALLOCATION_DISCLAIMER,
    )


def execute_allocation(
    *,
    scenario_id: str,
    scenario_city: str,
    graph: RoadGraph,
    demand: EvacuationDemandResponse,
    shelters: EvacuationSheltersResponse,
    assessments: list[EvacuationRoadAssessment],
    policy: AllocationPolicy,
    validation: AllocationValidationResponse,
    road_policy: RoadHazardPolicy | None = None,
) -> tuple[AllocationResultResponse, list, AllocationDiagnosticsResponse]:
    """Execute bounded deterministic reverse-Dijkstra multi-destination allocation."""
    t0 = time.perf_counter()
    deadline = time.monotonic() + (policy.max_computation_ms / 1000.0)
    fp = compute_graph_fingerprint(graph)

    by_edge = {r.edge_id: r for r in assessments}
    blocked, delays, uncertain, excluded_records = build_edge_restriction_table(
        graph, by_edge, policy, road_policy=road_policy
    )

    eligible_shelters = sorted(
        [s for s in shelters.shelters if s.eligible_for_capacity_assignment],
        key=lambda s: s.shelter_id,
    )

    # Resolve exact directed SnapAccess candidates for every eligible shelter (never substitute to_node!).
    shelter_access_map: dict[str, list[SnapAccess]] = {}
    unique_dest_nodes: dict[str, list[str]] = {}
    for sh in eligible_shelters:
        cands = resolve_snap_access_candidates(
            graph,
            sh.lat,
            sh.lon,
            max_snap_distance_m=policy.max_snap_distance_m,
            snapped_node_id=sh.snapped_node_id,
            snapped_edge_id=sh.snapped_edge_id,
            search_complete=sh.search_complete,
            snap_status=sh.snap_status,
        )
        shelter_access_map[sh.shelter_id] = cands
        for dc in cands:
            if dc.kind == "edge" and (dc.edge_id is None or dc.edge_id in blocked):
                continue
            dest_node = (
                dc.node_id
                if dc.kind == "node"
                else (graph.edges[dc.edge_id].from_node if dc.edge_id in graph.edges else None)
            )
            if dest_node is not None:
                unique_dest_nodes.setdefault(dest_node, []).append(sh.shelter_id)

    trees_by_dest_node: dict[str, ReverseDijkstraResult] = {}
    explored_total = 0
    limit_reasons: list[str] = []
    limit_reached = False

    for dest_node in sorted(unique_dest_nodes.keys()):
        label_sh = sorted(unique_dest_nodes[dest_node])[0]
        tr = reverse_dijkstra_from_shelter(
            graph,
            label_sh,
            dest_node,
            cost_mode=policy.cost_mode,
            blocked_edges=blocked,
            delay_multipliers=delays,
            max_expansions=policy.max_graph_expansions,
            deadline_monotonic=deadline,
        )
        trees_by_dest_node[dest_node] = tr
        explored_total += tr.explored_nodes
        if tr.limit_reached:
            limit_reached = True
            if tr.limit_reason:
                limit_reasons.append(tr.limit_reason)

    (
        routes_out,
        outcomes,
        shelter_usage,
        summary,
        reconstructed_edges_total,
        cap_limit_hit,
        cap_limit_reasons,
    ) = run_capacity_allocation(
        graph=graph,
        zones=demand.zones,
        eligible_shelters=eligible_shelters,
        shelter_access_map=shelter_access_map,
        trees_by_dest_node=trees_by_dest_node,
        delay_multipliers=delays,
        uncertain_edges=uncertain,
        blocked_edges=blocked,
        policy=policy,
        hazard_only_edges={
            ex.edge_id
            for ex in excluded_records
            if set(ex.reasons) <= {"flood_policy_closure", "fire_policy_closure"}
        },
        deadline_monotonic=deadline,
    )
    if cap_limit_hit:
        limit_reached = True
        limit_reasons.extend(cap_limit_reasons)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    now = _now_iso()
    status = "PARTIAL" if limit_reached else "COMPLETED"
    warnings: list[str] = []
    if policy.missing_hazard_policy == "ALLOW_WITH_UNCERTAINTY" and uncertain:
        warnings.append(
            f"{len(uncertain)} edge(s) with unavailable/partial hazard coverage were permitted under ALLOW_WITH_UNCERTAINTY; affected routes are NOT verified safe."
        )
    if limit_reached:
        warnings.append(f"Allocation stopped partially due to resource limit(s): {'; '.join(limit_reasons[:3])}")

    excluded_by_reason: dict[str, int] = {}
    for ex in excluded_records:
        all_rs = ex.reasons if ex.reasons else [ex.reason]
        for r_key in all_rs:
            excluded_by_reason[r_key] = excluded_by_reason.get(r_key, 0) + 1

    res = AllocationResultResponse(
        scenario_id=scenario_id,
        status=status,  # type: ignore[arg-type]
        policy=policy,
        road_policy=road_policy or RoadHazardPolicy(),
        graph_fingerprint=fp,
        city_name=scenario_city,
        complete=not limit_reached,
        limit_reached=limit_reached,
        limit_reasons=limit_reasons,
        computation_ms=elapsed_ms,
        summary=summary,
        outcomes=outcomes,
        shelter_usage=shelter_usage,
        excluded_edges_count=len(excluded_records),
        excluded_edges_sample=excluded_records[:200],
        validation_issues=validation.issues,
        warnings=warnings,
        limitations=list(_ALLOC_LIMITATIONS),
        computed_at=now,
    )
    diag = AllocationDiagnosticsResponse(
        scenario_id=scenario_id,
        status=status,  # type: ignore[arg-type]
        graph_fingerprint=fp,
        stale_or_invalidated=False,
        policy=policy,
        road_policy=road_policy or RoadHazardPolicy(),
        complete=not limit_reached,
        limit_reached=limit_reached,
        limit_reasons=limit_reasons,
        computation_ms=elapsed_ms,
        explored_nodes_total=explored_total,
        reconstructed_edges_total=reconstructed_edges_total,
        excluded_edges_count=len(excluded_records),
        excluded_edges_by_reason=excluded_by_reason,
        validation_issues=validation.issues,
        warnings=warnings,
        limitations=list(_ALLOC_LIMITATIONS),
        computed_at=now,
    )
    return res, routes_out, diag
