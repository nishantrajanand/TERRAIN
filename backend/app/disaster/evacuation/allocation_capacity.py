"""Deterministic capacity-constrained shelter allocation (Step 6.5.3.2).

Policy (explicitly NOT claimed globally optimal):
1. Sort demand items deterministically by (zone_id, cohort_id).
2. Resolve exact node or directed-edge SnapAccess candidates (never substitute endpoints).
3. Rank reachable strictly-eligible shelters by (route_cost, shelter_id).
4. Visit shelters in that order, filling each with whole vehicles up to its remaining capacity_persons:
   person demand takes the largest loads first; vehicle demand keeps vehicle order and skips
   any vehicle that does not fit.
5. Assign whole vehicles only (exact rational occupancy loads) — NEVER
   apply independent per-split ceil() and NEVER hide mismatches with max(0, ...) clamps.
6. Preserve unallocated residuals and explicit failure reasons for every demand unit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction

from app.disaster.evacuation.allocation_routing import (
    ReverseDijkstraResult,
    SnapAccess,
    evaluate_directed_access_cost,
    reverse_dijkstra_from_shelter,
    reconstruct_directed_access_route,
    resolve_snap_access_candidates,
)
from app.disaster.evacuation.allocation_schemas import (
    AllocationCohortOutcome,
    AllocationPolicy,
    AllocationRouteRecord,
    AllocationShelterUsage,
    AllocationSummaryMetrics,
    UnallocatedReason,
)
from app.disaster.evacuation.demand import DemandZoneRecord
from app.disaster.evacuation.shelters import ShelterRecord
from app.traffic.road_graph import RoadGraph


def _ppv_fraction(ppv: float) -> Fraction:
    frac = Fraction(str(float(ppv)))
    if frac <= 0:
        raise ValueError(f"persons_per_vehicle must be positive, got {ppv}.")
    return frac


def _vehicle_loads(persons: int, vehicles: int, ppv_frac: Fraction) -> dict[int, int]:
    """Whole-vehicle occupancies as {persons_in_vehicle: vehicle_count}.

    Vehicle k <= n carries ceil(k*ppv) - ceil((k-1)*ppv); a final remainder vehicle carries the rest.
    sum(load * count) == persons and sum(count) == vehicles.
    """
    n = min(vehicles, math.floor(Fraction(persons) / ppv_frac))
    base = math.ceil(n * ppv_frac)
    lo, hi = math.floor(ppv_frac), math.ceil(ppv_frac)
    n_hi = base - n * lo if hi != lo else 0
    loads: dict[int, int] = {}

    def _add(load: int, count: int) -> None:
        if count:
            loads[load] = loads.get(load, 0) + count

    _add(hi, n_hi)
    _add(lo, n - n_hi)
    tail = vehicles - n
    if tail:
        rest = persons - base
        if rest == 0 and hi >= 2 and loads.get(hi):
            # Never emit an empty vehicle when a rider can be moved from a fuller one.
            _add(hi, -1)
            _add(hi - 1, 1)
            rest = 1
        _add(rest, 1)
        _add(0, tail - 1)
    return {k: v for k, v in loads.items() if v}


def _take_vehicles(
    cursor: int, ahead: set[int], total: int, free: int, ppv_frac: Fraction
) -> tuple[int, int, int]:
    """Seat vehicles 1..total, in order, into `free` seats, skipping any that does not fit.

    Vehicle k carries ceil(k*ppv) - ceil((k-1)*ppv). Vehicles 1..cursor and those in `ahead`
    are already placed; `ahead` is updated in place. Returns (persons, vehicles, new_cursor).
    Uses arithmetic rather than a list because vehicle demand has no upper bound.
    """
    lo, hi = math.floor(ppv_frac), math.ceil(ppv_frac)

    def cum(k: int) -> int:
        return math.ceil(k * ppv_frac)

    def load_of(k: int) -> int:
        return cum(k) - cum(k - 1)

    def waiting_persons(end: int) -> int:
        return cum(end) - cum(cursor) - sum(load_of(k) for k in ahead if k <= end)

    # Longest run of waiting vehicles that fits.
    left, right = cursor, total
    while left < right:
        mid = (left + right + 1) // 2
        if waiting_persons(mid) <= free:
            left = mid
        else:
            right = mid - 1
    stop = left
    persons = waiting_persons(stop)
    vehicles = stop - cursor - sum(1 for k in ahead if k <= stop)
    ahead.difference_update([k for k in ahead if k <= stop])

    # The next vehicle is too big. At most one later, smaller one can use the seats left.
    if lo < hi and lo <= free - persons:
        def smaller_waiting(end: int) -> int:
            all_small = (end - stop) * hi - (cum(end) - cum(stop))
            return all_small - sum(1 for k in ahead if k <= end and load_of(k) == lo)

        if smaller_waiting(total) > 0:
            left, right = stop + 1, total
            while left < right:
                mid = (left + right) // 2
                if smaller_waiting(mid) > 0:
                    right = mid
                else:
                    left = mid + 1
            ahead.add(left)
            persons += lo
            vehicles += 1
    return persons, vehicles, stop


@dataclass(frozen=True)
class _DemandWorkItem:
    zone_id: str
    cohort_id: str | None
    label: str
    center_lat: float
    center_lon: float
    demand_mode: str  # "persons" | "vehicles" | "unavailable"
    persons: int | None
    vehicles: int | None
    persons_per_vehicle: float
    is_explicit_zero: bool


def _flatten_demand_items(zones: list[DemandZoneRecord]) -> tuple[list[_DemandWorkItem], int]:
    """Flatten zones/cohorts deterministically sorted by (zone_id, cohort_id) without double counting."""
    items: list[_DemandWorkItem] = []
    partial_zones = 0
    for z in sorted(zones, key=lambda x: x.zone_id):
        if z.has_unavailable_cohorts and z.demand_mode != "unavailable":
            partial_zones += 1
        if z.cohorts:
            for c in sorted(z.cohorts, key=lambda x: x.cohort_id):
                items.append(
                    _DemandWorkItem(
                        zone_id=z.zone_id,
                        cohort_id=c.cohort_id,
                        label=f"{z.name} / {c.label}",
                        center_lat=z.center_lat,
                        center_lon=z.center_lon,
                        demand_mode=c.demand_mode,
                        persons=c.person_count,
                        vehicles=c.converted_vehicles if c.demand_mode == "vehicles" else None,
                        persons_per_vehicle=c.persons_per_vehicle,
                        is_explicit_zero=c.is_explicit_zero,
                    )
                )
        else:
            items.append(
                _DemandWorkItem(
                    zone_id=z.zone_id,
                    cohort_id=None,
                    label=z.name,
                    center_lat=z.center_lat,
                    center_lon=z.center_lon,
                    demand_mode=z.demand_mode,
                    persons=z.person_count,
                    vehicles=z.vehicle_count,
                    persons_per_vehicle=z.persons_per_vehicle,
                    is_explicit_zero=z.is_explicit_zero,
                )
            )
    return items, partial_zones


def run_capacity_allocation(
    *,
    graph: RoadGraph,
    zones: list[DemandZoneRecord],
    eligible_shelters: list[ShelterRecord],
    shelter_access_map: dict[str, list[SnapAccess]],
    trees_by_dest_node: dict[str, ReverseDijkstraResult],
    delay_multipliers: dict[str, float],
    uncertain_edges: set[str],
    blocked_edges: set[str],
    policy: AllocationPolicy,
    hazard_only_edges: set[str] | None = None,
    deadline_monotonic: float | None = None,
) -> tuple[
    list[AllocationRouteRecord],
    list[AllocationCohortOutcome],
    list[AllocationShelterUsage],
    AllocationSummaryMetrics,
    int,
    bool,
    list[str],
]:
    """Run deterministic greedy capacity-aware allocation with exact invariant conservation."""
    work_items, partial_zones = _flatten_demand_items(zones)
    ordered_shelters = sorted(eligible_shelters, key=lambda s: s.shelter_id)
    remaining_cap: dict[str, int] = {
        s.shelter_id: int(s.capacity_persons or 0) for s in ordered_shelters
    }
    allocated_to_shelter: dict[str, int] = {s.shelter_id: 0 for s in ordered_shelters}
    routes_per_shelter: dict[str, int] = {s.shelter_id: 0 for s in ordered_shelters}

    routes_out: list[AllocationRouteRecord] = []
    outcomes: list[AllocationCohortOutcome] = []
    failures_by_reason: dict[str, int] = {}
    limit_reasons: list[str] = []
    limit_reached = False
    reconstructed_edges_total = 0

    def _bump_fail(reason: UnallocatedReason) -> None:
        failures_by_reason[reason] = failures_by_reason.get(reason, 0) + 1

    total_known_p = allocated_p = unallocated_p = 0
    total_known_v = allocated_v = unallocated_v = 0
    unavail_items = served_items = partial_items = unserved_items = zero_items = skipped_items = 0
    cost_unit = "m" if policy.cost_mode == "distance" else "s"

    # Cache exact SnapAccess candidates per zone coordinate so cohorts share one snap.
    snap_cache: dict[tuple[float, float], list[SnapAccess]] = {}

    route_seq = 0
    diag_trees: dict[tuple[str, frozenset[str]], ReverseDijkstraResult] = {}

    def _reachable(origins: list[SnapAccess], blocked: set[str]) -> bool | None:
        """Is any eligible shelter reachable with `blocked` closed? None = search stopped early."""
        unknown = False
        for sh in ordered_shelters:
            for dc in shelter_access_map.get(sh.shelter_id, []):
                edge = graph.edges.get(dc.edge_id) if dc.kind == "edge" else None
                dest = dc.node_id if dc.kind == "node" else (edge.from_node if edge else None)
                if dest is None:
                    continue
                key = (dest, frozenset(blocked))
                if key not in diag_trees:
                    diag_trees[key] = reverse_dijkstra_from_shelter(
                        graph, sh.shelter_id, dest, cost_mode="distance", blocked_edges=blocked,
                        delay_multipliers={}, max_expansions=policy.max_graph_expansions,
                        deadline_monotonic=deadline_monotonic,
                    )
                tree = diag_trees[key]
                for oc in origins:
                    if evaluate_directed_access_cost(
                        graph, oc, dc, tree, cost_mode="distance",
                        blocked_edges=blocked, delay_multipliers={},
                    ) is not None:
                        return True
                unknown = unknown or not tree.complete
        return None if unknown else False

    for item in work_items:
        # 1. Unavailable demand
        if item.demand_mode == "unavailable":
            unavail_items += 1
            _bump_fail("DEMAND_UNAVAILABLE")
            outcomes.append(
                AllocationCohortOutcome(
                    zone_id=item.zone_id,
                    cohort_id=item.cohort_id,
                    label=item.label,
                    demand_mode="unavailable",
                    status="UNAVAILABLE",
                    unallocated_reason="DEMAND_UNAVAILABLE",
                    note="Demand is UNAVAILABLE; missing population is never converted to zero.",
                )
            )
            continue

        # 2. Explicit zero demand
        if item.is_explicit_zero:
            zero_items += 1
            outcomes.append(
                AllocationCohortOutcome(
                    zone_id=item.zone_id,
                    cohort_id=item.cohort_id,
                    label=item.label,
                    demand_mode=item.demand_mode,  # type: ignore[arg-type]
                    requested_persons=0 if item.demand_mode == "persons" else None,
                    requested_vehicles=0 if item.demand_mode == "vehicles" else None,
                    status="EXPLICIT_ZERO",
                    note="Explicit zero demand; no evacuation route required.",
                )
            )
            continue

        ppv_frac = _ppv_fraction(item.persons_per_vehicle)
        if item.demand_mode == "persons":
            req_p = int(item.persons or 0)
            req_v = math.ceil(Fraction(req_p) / ppv_frac)
        else:
            req_v = int(item.vehicles or 0)
            req_p = math.ceil(Fraction(req_v) * ppv_frac)
        total_known_p += req_p
        total_known_v += req_v

        if not ordered_shelters:
            unserved_items += 1
            unallocated_p += req_p
            unallocated_v += req_v
            _bump_fail("NO_ELIGIBLE_SHELTER")
            outcomes.append(
                AllocationCohortOutcome(
                    zone_id=item.zone_id,
                    cohort_id=item.cohort_id,
                    label=item.label,
                    demand_mode=item.demand_mode,  # type: ignore[arg-type]
                    requested_persons=req_p if item.demand_mode == "persons" else None,
                    unallocated_persons=req_p if item.demand_mode == "persons" else 0,
                    requested_vehicles=req_v if item.demand_mode == "vehicles" else None,
                    unallocated_vehicles=req_v if item.demand_mode == "vehicles" else 0,
                    status="UNSERVED",
                    unallocated_reason="NO_ELIGIBLE_SHELTER",
                    note="No strictly eligible (approved, OPEN, positive capacity, verified non-exposed) shelter available.",
                )
            )
            continue

        coord_key = (item.center_lat, item.center_lon)
        if coord_key not in snap_cache:
            snap_cache[coord_key] = resolve_snap_access_candidates(
                graph,
                item.center_lat,
                item.center_lon,
                max_snap_distance_m=policy.max_snap_distance_m,
            )
        origin_cands = snap_cache[coord_key]

        if not origin_cands:
            unserved_items += 1
            unallocated_p += req_p
            unallocated_v += req_v
            _bump_fail("INCOMPLETE_GRAPH_COVERAGE")
            outcomes.append(
                AllocationCohortOutcome(
                    zone_id=item.zone_id,
                    cohort_id=item.cohort_id,
                    label=item.label,
                    demand_mode=item.demand_mode,  # type: ignore[arg-type]
                    requested_persons=req_p if item.demand_mode == "persons" else None,
                    unallocated_persons=req_p if item.demand_mode == "persons" else 0,
                    requested_vehicles=req_v if item.demand_mode == "vehicles" else None,
                    unallocated_vehicles=req_v if item.demand_mode == "vehicles" else 0,
                    status="UNSERVED",
                    unallocated_reason="INCOMPLETE_GRAPH_COVERAGE",
                    note="Origin could not be snapped cleanly to the active vehicular road graph.",
                )
            )
            continue

        # Rank all reachable eligible shelters deterministically: (cost, shelter_id, orig_label, dest_label).
        unevaluated = False
        ranked: list[tuple[float, ShelterRecord, SnapAccess, SnapAccess, ReverseDijkstraResult | None]] = []
        for sh in ordered_shelters:
            dest_cands = shelter_access_map.get(sh.shelter_id, [])
            best_pair: tuple[float, SnapAccess, SnapAccess, ReverseDijkstraResult | None] | None = None
            for oc in origin_cands:
                for dc in dest_cands:
                    dest_node = (
                        dc.node_id
                        if dc.kind == "node"
                        else (graph.edges[dc.edge_id].from_node if dc.edge_id in graph.edges else None)
                    )
                    tree = trees_by_dest_node.get(dest_node) if dest_node is not None else None
                    c_val = evaluate_directed_access_cost(
                        graph,
                        oc,
                        dc,
                        tree,
                        cost_mode=policy.cost_mode,
                        blocked_edges=blocked_edges,
                        delay_multipliers=delay_multipliers,
                    )
                    if c_val is None:
                        if tree is not None and not tree.complete:
                            unevaluated = True  # search stopped early: not proven unreachable
                        continue
                    key_cand = (round(c_val, 6), oc.label, dc.label)
                    if best_pair is None or key_cand < (round(best_pair[0], 6), best_pair[1].label, best_pair[2].label):
                        best_pair = (c_val, oc, dc, tree)
            if best_pair is not None:
                ranked.append((best_pair[0], sh, best_pair[1], best_pair[2], best_pair[3]))
        ranked.sort(key=lambda t: (round(t[0], 6), t[1].shelter_id, t[2].label, t[3].label))

        if not ranked:
            reason: UnallocatedReason
            why = "No directed road connects this demand access point to any eligible shelter."
            if unevaluated:
                reason = "COMPUTATION_LIMIT"
                why = "A computation limit stopped routing before this demand was evaluated."
                skipped_items += 1
            else:
                unserved_items += 1
                if not blocked_edges or _reachable(origin_cands, set()) is False:
                    reason = "NO_DIRECTED_ROUTE"
                elif _reachable(origin_cands, blocked_edges - (hazard_only_edges or set())) is True:
                    reason = "HAZARD_RESTRICTION"
                    why = "A route exists only through roads closed by the flood or fire policy."
                else:
                    reason = "ROUTE_UNAVAILABLE_UNDER_RESTRICTIONS"
                    why = (
                        "No route under current restrictions. Hazard closures alone are not shown to be the "
                        "cause (manual closures, missing hazard data or a combination may be)."
                    )
            unallocated_p += req_p
            unallocated_v += req_v
            _bump_fail(reason)
            outcomes.append(
                AllocationCohortOutcome(
                    zone_id=item.zone_id,
                    cohort_id=item.cohort_id,
                    label=item.label,
                    demand_mode=item.demand_mode,  # type: ignore[arg-type]
                    requested_persons=req_p if item.demand_mode == "persons" else None,
                    unallocated_persons=req_p if item.demand_mode == "persons" else 0,
                    requested_vehicles=req_v if item.demand_mode == "vehicles" else None,
                    unallocated_vehicles=req_v if item.demand_mode == "vehicles" else 0,
                    status="NOT_EVALUATED" if unevaluated else "UNSERVED",
                    unallocated_reason=reason,
                    note=why,
                )
            )
            continue

        loads = _vehicle_loads(req_p, req_v, ppv_frac)
        item_alloc_p = 0
        route_failed: set[str] = set()
        item_alloc_v = 0
        item_routes = 0
        cursor, ahead = 0, set()  # vehicle demand: which vehicles are already placed

        # One pass is enough: each visit leaves no remaining vehicle that would still fit.
        for _, sh, orig_acc, dest_acc, tree in ranked:
            if item_alloc_v >= req_v:
                break
            cap_left = remaining_cap[sh.shelter_id]
            if cap_left <= 0:
                continue

            if len(routes_out) >= policy.max_routes:
                limit_reached = True
                unevaluated = True
                msg = f"max_routes ({policy.max_routes}) reached."
                if msg not in limit_reasons:
                    limit_reasons.append(msg)
                break

            rec = reconstruct_directed_access_route(
                graph,
                orig_acc,
                dest_acc,
                tree,
                cost_mode=policy.cost_mode,
                blocked_edges=blocked_edges,
                delay_multipliers=delay_multipliers,
                uncertain_edges=uncertain_edges,
                max_geometry_points=policy.max_geometry_points_per_route,
            )
            if rec is None:
                route_failed.add(sh.shelter_id)
                continue

            if reconstructed_edges_total + len(rec.edge_ids) > policy.max_reconstructed_edges:
                limit_reached = True
                unevaluated = True
                msg = f"max_reconstructed_edges ({policy.max_reconstructed_edges}) reached."
                if msg not in limit_reasons:
                    limit_reasons.append(msg)
                break

            # Vehicles are indivisible in BOTH modes: one vehicle's occupants go to one shelter.
            taken: dict[int, int] = {}
            if item.demand_mode == "persons":
                # Largest whole loads first; smaller loads may use leftover seats.
                free = cap_left
                for load in sorted(loads, reverse=True):
                    n_fit = loads[load] if load == 0 else min(loads[load], free // load)
                    if n_fit:
                        taken[load] = n_fit
                        free -= load * n_fit
                take_v = sum(taken.values())
                take_p = cap_left - free
            else:
                # Keep vehicle order, but a vehicle that does not fit never blocks a later, smaller one.
                take_p, take_v, cursor = _take_vehicles(cursor, ahead, req_v, cap_left, ppv_frac)
                lo, hi = math.floor(ppv_frac), math.ceil(ppv_frac)
                n_hi = take_p - take_v * lo if hi != lo else 0
                taken = {load: n for load, n in ((hi, n_hi), (lo, take_v - n_hi)) if n}
            if take_v <= 0:
                continue

            if take_p > cap_left:
                raise RuntimeError(
                    f"Capacity invariant violated for shelter '{sh.shelter_id}': {take_p} > {cap_left}."
                )

            for load, n_taken in taken.items():
                loads[load] -= n_taken
            remaining_cap[sh.shelter_id] -= take_p
            allocated_to_shelter[sh.shelter_id] += take_p
            item_alloc_p += take_p
            item_alloc_v += take_v
            routes_per_shelter[sh.shelter_id] += 1
            reconstructed_edges_total += len(rec.edge_ids)
            item_routes += 1
            route_seq += 1

            is_zero_dist = len(rec.edge_ids) == 0 and rec.distance_m == 0.0
            if rec.uncertain_edge_count > 0:
                unc_lbl = "UNCERTAIN_COVERAGE"
            elif rec.speed_provenance == "ESTIMATED":
                unc_lbl = "UNVERIFIED_SPEED"
            else:
                unc_lbl = "SCREENED_COVERED"

            if rec.uncertain_edge_count > 0:
                note = "Route contains uncertain/unscreened hazard edges under ALLOW_WITH_UNCERTAINTY policy — NOT verified safe."
            elif is_zero_dist:
                note = "Zero-distance route (same projected access location); speed measurement not applicable."
            else:
                note = "Screening route only — does NOT guarantee emergency access."

            routes_out.append(
                AllocationRouteRecord(
                    route_id=f"rt-{route_seq:04d}",
                    zone_id=item.zone_id,
                    cohort_id=item.cohort_id,
                    shelter_id=sh.shelter_id,
                    origin_node_id=orig_acc.label,
                    destination_node_id=dest_acc.label,
                    origin_edge_id=orig_acc.edge_id,
                    origin_edge_t=round(orig_acc.edge_t, 6) if orig_acc.edge_t is not None else None,
                    origin_access_coord=[round(orig_acc.lon, 7), round(orig_acc.lat, 7)],
                    destination_edge_id=dest_acc.edge_id,
                    destination_edge_t=round(dest_acc.edge_t, 6) if dest_acc.edge_t is not None else None,
                    destination_access_coord=[round(dest_acc.lon, 7), round(dest_acc.lat, 7)],
                    partial_origin_distance_m=rec.partial_origin_distance_m,
                    partial_destination_distance_m=rec.partial_destination_distance_m,
                    allocated_persons=take_p,
                    allocated_vehicles=take_v,
                    demand_mode=item.demand_mode,  # type: ignore[arg-type]
                    edge_ids=rec.edge_ids,
                    node_ids=rec.node_ids,
                    geometry=rec.geometry,
                    geometry_downsampled=rec.geometry_downsampled,
                    distance_m=rec.distance_m,
                    estimated_cost=rec.estimated_cost,
                    estimated_travel_time_s=rec.estimated_travel_time_s,
                    cost_unit=cost_unit,  # type: ignore[arg-type]
                    cost_provenance=rec.speed_provenance,  # type: ignore[arg-type]
                    explored_nodes=rec.explored_nodes,
                    routing_complete=rec.routing_complete,
                    graph_coverage_status="PARTIAL" if (rec.uncertain_edge_count > 0 or not rec.routing_complete) else "FULL",
                    uncertainty_status=unc_lbl,  # type: ignore[arg-type]
                    uncertain_edge_count=rec.uncertain_edge_count,
                    restricted_edges_excluded_count=len(blocked_edges),
                    note=note,
                )
            )

        item_unalloc_p = req_p - item_alloc_p
        item_unalloc_v = req_v - item_alloc_v
        if item_unalloc_p < 0 or item_unalloc_v < 0:
            raise RuntimeError(
                f"Conservation invariant violated for item ({item.zone_id}, {item.cohort_id}): "
                f"alloc=({item_alloc_p}p,{item_alloc_v}v) > req=({req_p}p,{req_v}v)."
            )

        allocated_p += item_alloc_p
        allocated_v += item_alloc_v
        unallocated_p += item_unalloc_p
        unallocated_v += item_unalloc_v

        def _shortfall_reason() -> UnallocatedReason:
            spare = [x for x in ordered_shelters if remaining_cap[x.shelter_id] > 0]
            if not spare:
                return "SHELTER_CAPACITY_EXHAUSTED"
            if unevaluated:
                return "COMPUTATION_LIMIT"
            next_load = min(load for load, count in loads.items() if count > 0)
            routable = {e[1].shelter_id for e in ranked} - route_failed
            if any(x.shelter_id not in routable and remaining_cap[x.shelter_id] >= next_load for x in spare):
                return "AVAILABLE_CAPACITY_UNREACHABLE"
            return "VEHICLE_LOAD_EXCEEDS_REMAINING_CAPACITY"

        fully_done = (item_unalloc_p == 0) if item.demand_mode == "persons" else (item_unalloc_v == 0)
        fail_reason = None if fully_done else _shortfall_reason()
        if fully_done:
            served_items += 1
            st_lbl = "SERVED"
        elif item_alloc_p > 0 or item_alloc_v > 0:
            partial_items += 1
            st_lbl = "PARTIALLY_SERVED"
        elif fail_reason == "COMPUTATION_LIMIT":
            skipped_items += 1
            st_lbl = "NOT_EVALUATED"
        else:
            unserved_items += 1
            st_lbl = "UNSERVED"
        if fail_reason is not None:
            _bump_fail(fail_reason)

        outcomes.append(
            AllocationCohortOutcome(
                zone_id=item.zone_id,
                cohort_id=item.cohort_id,
                label=item.label,
                demand_mode=item.demand_mode,  # type: ignore[arg-type]
                requested_persons=req_p if item.demand_mode == "persons" else None,
                allocated_persons=item_alloc_p if item.demand_mode == "persons" else 0,
                unallocated_persons=item_unalloc_p if item.demand_mode == "persons" else 0,
                requested_vehicles=req_v if item.demand_mode == "vehicles" else None,
                allocated_vehicles=item_alloc_v if item.demand_mode == "vehicles" else 0,
                unallocated_vehicles=item_unalloc_v if item.demand_mode == "vehicles" else 0,
                status=st_lbl,  # type: ignore[arg-type]
                unallocated_reason=fail_reason,
                route_count=item_routes,
            )
        )

    # Hard conservation invariants (never masked by clamping).
    if allocated_p + unallocated_p != total_known_p:
        raise RuntimeError(
            f"Person conservation failed: {allocated_p} + {unallocated_p} != {total_known_p}."
        )
    if allocated_v + unallocated_v != total_known_v:
        raise RuntimeError(
            f"Vehicle conservation failed: {allocated_v} + {unallocated_v} != {total_known_v}."
        )

    shelter_usage: list[AllocationShelterUsage] = []
    total_cap = 0
    rem_cap_total = 0
    used_shelters = 0
    for sh in ordered_shelters:
        cap = int(sh.capacity_persons or 0)
        used = allocated_to_shelter[sh.shelter_id]
        rem = remaining_cap[sh.shelter_id]
        if used > cap or rem < 0 or used + rem != cap:
            raise RuntimeError(
                f"Shelter capacity invariant violated for '{sh.shelter_id}': used={used}, rem={rem}, cap={cap}."
            )
        total_cap += cap
        rem_cap_total += rem
        if used > 0:
            used_shelters += 1
        shelter_usage.append(
            AllocationShelterUsage(
                shelter_id=sh.shelter_id,
                name=sh.name,
                capacity_persons=cap,
                allocated_persons=used,
                remaining_capacity_persons=rem,
                utilization_pct=round((used / cap) * 100.0, 1) if cap > 0 else 0.0,
                route_count=routes_per_shelter[sh.shelter_id],
            )
        )

    summary = AllocationSummaryMetrics(
        total_known_persons=total_known_p,
        allocated_persons=allocated_p,
        unallocated_persons=unallocated_p,
        total_known_vehicles=total_known_v,
        allocated_vehicles=allocated_v,
        unallocated_vehicles=unallocated_v,
        unavailable_demand_items=unavail_items,
        partially_known_zones=partial_zones,
        served_items=served_items,
        partially_served_items=partial_items,
        unserved_items=unserved_items,
        explicit_zero_items=zero_items,
        not_evaluated_items=skipped_items,
        eligible_shelters=len(ordered_shelters),
        used_shelters=used_shelters,
        total_eligible_capacity_persons=total_cap,
        remaining_capacity_persons=rem_cap_total,
        total_routes_created=len(routes_out),
        failures_by_reason=failures_by_reason,
    )

    return (
        routes_out,
        outcomes,
        shelter_usage,
        summary,
        reconstructed_edges_total,
        limit_reached,
        limit_reasons,
    )
