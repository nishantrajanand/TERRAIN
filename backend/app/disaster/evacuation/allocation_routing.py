"""Directed reverse multi-source Dijkstra routing for Step 6.5.3 evacuation allocation.

Reuses TERRAIN's existing Traffic RoadGraph (read-only) without duplicating the network.
Preserves directed one-way edges by traversing `graph.in_adj` backwards from each
shelter destination so reconstructed forward routes obey every one-way rule.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import time
from dataclasses import dataclass
from typing import Literal

from app.disaster.evacuation.allocation_schemas import (
    AllocationExcludedEdge,
    AllocationPolicy,
    CostMode,
    ExclusionReason,
)
from app.disaster.evacuation.schemas import EvacuationRoadAssessment, RoadHazardPolicy
from app.disaster.evacuation.shelters import snap_coord_to_graph
from app.traffic.road_graph import RoadGraph, haversine_m


def _wrap_lon_delta_deg(dlon: float) -> float:
    return ((dlon + 180.0) % 360.0) - 180.0


def compute_graph_fingerprint(graph: RoadGraph | None) -> str | None:
    """Deterministic SHA-256 digest of complete RoadGraph identity, topology, geometry, and attributes."""
    if graph is None or not graph.edges:
        return None
    nodes_payload = [
        {
            "id": nid,
            "lat": round(float(n.lat), 7),
            "lon": round(float(n.lon), 7),
            "in_degree": int(n.in_degree),
            "out_degree": int(n.out_degree),
            "is_intersection": bool(n.is_intersection),
            "has_signal": bool(n.has_signal),
            "signal_source": str(n.signal_source or ""),
            "component_id": int(n.component_id),
        }
        for nid in sorted(graph.nodes.keys())
        for n in (graph.nodes[nid],)
    ]
    edges_payload = [
        {
            "id": eid,
            "from_node": str(e.from_node),
            "to_node": str(e.to_node),
            "osm_id": None if e.osm_id is None else int(e.osm_id),
            "road_class": str(e.road_class or ""),
            "direction": str(e.direction or ""),
            "is_oneway": bool(e.is_oneway),
            "is_bridge": bool(e.is_bridge),
            "is_tunnel": bool(e.is_tunnel),
            "length_m": round(float(e.length_m), 4),
            "lanes": int(e.lanes),
            "lanes_status": str(e.lanes_status or ""),
            "speed_limit_kph": round(float(e.speed_limit_kph), 3),
            "speed_limit_status": str(e.speed_limit_status or ""),
            "capacity_vph": round(float(e.capacity_vph), 3),
            "geometry": [[round(float(p[0]), 7), round(float(p[1]), 7)] for p in e.geometry],
        }
        for eid in sorted(graph.edges.keys())
        for e in (graph.edges[eid],)
    ]
    canonical = json.dumps(
        {
            "location_name": (graph.location_name or "").strip().lower(),
            "connected_components": int(graph.connected_components),
            "nodes": nodes_payload,
            "edges": edges_payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def build_edge_restriction_table(
    graph: RoadGraph,
    assessments_by_edge: dict[str, EvacuationRoadAssessment],
    policy: AllocationPolicy,
    *,
    road_policy: RoadHazardPolicy | None = None,
) -> tuple[set[str], dict[str, float], set[str], list[AllocationExcludedEdge]]:
    """Classify every graph edge into blocked, delay-multiplied, or uncertain.

    Rules:
    - MANUALLY_CLOSED always blocks the directed edge AND preserves independent hazard reasons.
    - Flood and Fire policy closures are evaluated independently so dual closures keep ALL reasons.
    - Earthquake caution/shaking alone NEVER auto-closes edges (delay only).
    - Missing/partial hazard coverage follows `policy.missing_hazard_policy`:
      EXCLUDE_AFFECTED (default) excludes the edge; ALLOW_WITH_UNCERTAINTY permits it flagged uncertain.
    """
    blocked: set[str] = set()
    delays: dict[str, float] = {}
    uncertain: set[str] = set()
    excluded_records: list[AllocationExcludedEdge] = []

    fire_active_close_enabled = (
        True if road_policy is None else bool(road_policy.fire_close_on_active_cell)
    )
    flood_close_enabled = (
        True if road_policy is None else bool(road_policy.flood_enable_impassable_closure)
    )

    for eid in sorted(graph.edges.keys()):
        ra = assessments_by_edge.get(eid)
        if ra is None:
            if policy.missing_hazard_policy == "EXCLUDE_AFFECTED":
                blocked.add(eid)
                rs: list[ExclusionReason] = ["hazard_data_unavailable"]
                excluded_records.append(
                    AllocationExcludedEdge(
                        edge_id=eid,
                        reason=rs[0],
                        reasons=rs,
                        overall_status="UNASSESSED",
                    )
                )
            else:
                uncertain.add(eid)
            continue

        reasons: list[ExclusionReason] = []
        is_manual = bool(ra.manual_closure or ra.overall_status == "MANUALLY_CLOSED")
        if is_manual:
            reasons.append("manual_closure")

        has_flood_policy_closure = flood_close_enabled and any(
            f.hazard_type == "FLOOD" and f.status == "HAZARD_IMPACTED" for f in ra.findings
        )
        has_fire_policy_closure = fire_active_close_enabled and any(
            f.hazard_type == "FIRE"
            and f.status == "HAZARD_IMPACTED"
            and "burning/burned" in (f.note or "").lower()
            for f in ra.findings
        )
        if has_flood_policy_closure:
            reasons.append("flood_policy_closure")
        if has_fire_policy_closure:
            reasons.append("fire_policy_closure")

        # Fallback only if caller supplied a synthetic blocked assessment without matching findings.
        if ra.is_blocked_by_policy and not reasons:
            if any(f.hazard_type == "FIRE" and f.status == "HAZARD_IMPACTED" for f in ra.findings):
                reasons.append("fire_policy_closure")
            else:
                reasons.append("flood_policy_closure")

        incomplete_cov = (
            ra.coverage_state in ("UNAVAILABLE", "PARTIAL")
            or ra.overall_status == "HAZARD_DATA_UNAVAILABLE"
        )
        if reasons:
            if incomplete_cov:
                reasons.append(
                    "partial_hazard_coverage"
                    if ra.coverage_state == "PARTIAL"
                    else "incomplete_hazard_coverage"
                )
            blocked.add(eid)
            excluded_records.append(
                AllocationExcludedEdge(
                    edge_id=eid,
                    reason=reasons[0],
                    reasons=reasons,
                    overall_status=ra.overall_status,
                )
            )
            continue

        if incomplete_cov:
            cov_reason: ExclusionReason = (
                "partial_hazard_coverage"
                if ra.coverage_state == "PARTIAL"
                else "hazard_data_unavailable"
            )
            if policy.missing_hazard_policy == "EXCLUDE_AFFECTED":
                blocked.add(eid)
                excluded_records.append(
                    AllocationExcludedEdge(
                        edge_id=eid,
                        reason=cov_reason,
                        reasons=[cov_reason],
                        overall_status=ra.overall_status,
                    )
                )
            else:
                uncertain.add(eid)
                if ra.delay_multiplier is not None and ra.delay_multiplier > 1.0:
                    delays[eid] = float(ra.delay_multiplier)
            continue

        if ra.delay_multiplier is not None and ra.delay_multiplier > 1.0:
            delays[eid] = float(ra.delay_multiplier)

    return blocked, delays, uncertain, excluded_records


@dataclass(frozen=True)
class SnapAccess:
    """Directed graph access point — either an exact node or a projected position on a directed edge."""

    kind: Literal["node", "edge"]
    lat: float
    lon: float
    node_id: str | None = None
    edge_id: str | None = None
    edge_t: float | None = None
    dist_from_start_m: float = 0.0
    dist_to_end_m: float = 0.0
    snap_distance_m: float = 0.0

    @property
    def label(self) -> str:
        if self.kind == "node" and self.node_id is not None:
            return self.node_id
        t_val = 0.0 if self.edge_t is None else self.edge_t
        return f"edge:{self.edge_id}@{t_val:.4f}"


def _edge_cum_lengths(geometry: list[list[float]]) -> tuple[list[float], float]:
    cum = [0.0]
    for i in range(len(geometry) - 1):
        lon1, lat1 = float(geometry[i][0]), float(geometry[i][1])
        lon2, lat2 = float(geometry[i + 1][0]), float(geometry[i + 1][1])
        cum.append(cum[-1] + haversine_m(lon1, lat1, lon2, lat2))
    return cum, cum[-1]


def project_point_onto_polyline(
    lat: float,
    lon: float,
    geometry: list[list[float]],
    edge_length_m: float,
) -> tuple[float, float, float, float, float, float]:
    """Project (lat, lon) onto directed polyline geometry.

    Returns (proj_lat, proj_lon, t_0_1, dist_from_start_m, dist_to_end_m, perp_dist_m).
    """
    if not geometry:
        return lat, lon, 0.0, 0.0, 0.0, math.inf
    if len(geometry) == 1:
        p_lon, p_lat = float(geometry[0][0]), float(geometry[0][1])
        return p_lat, p_lon, 0.0, 0.0, max(0.0, edge_length_m), haversine_m(lon, lat, p_lon, p_lat)

    cum, poly_len = _edge_cum_lengths(geometry)
    cos_lat = max(0.05, math.cos(math.radians(lat)))
    best_d = math.inf
    best_proj_lon = float(geometry[0][0])
    best_proj_lat = float(geometry[0][1])
    best_s = 0.0

    for i in range(len(geometry) - 1):
        lon1, lat1 = float(geometry[i][0]), float(geometry[i][1])
        lon2, lat2 = float(geometry[i + 1][0]), float(geometry[i + 1][1])
        x1 = _wrap_lon_delta_deg(lon1 - lon) * 111320.0 * cos_lat
        y1 = (lat1 - lat) * 111320.0
        dx = _wrap_lon_delta_deg(lon2 - lon1) * 111320.0 * cos_lat
        dy = (lat2 - lat1) * 111320.0
        seg2 = dx * dx + dy * dy
        if seg2 <= 1e-12:
            seg_t = 0.0
            d = math.hypot(x1, y1)
        else:
            seg_t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / seg2))
            d = math.hypot(x1 + seg_t * dx, y1 + seg_t * dy)
        if d < best_d - 1e-12:
            best_d = d
            best_proj_lon = lon1 + seg_t * _wrap_lon_delta_deg(lon2 - lon1)
            if best_proj_lon > 180.0:
                best_proj_lon -= 360.0
            elif best_proj_lon < -180.0:
                best_proj_lon += 360.0
            best_proj_lat = lat1 + seg_t * (lat2 - lat1)
            seg_m = cum[i + 1] - cum[i]
            best_s = cum[i] + seg_t * seg_m

    if poly_len <= 1e-9:
        return best_proj_lat, best_proj_lon, 0.0, 0.0, 0.0, best_d

    t = max(0.0, min(1.0, best_s / poly_len))
    eff_len = max(0.0, float(edge_length_m)) if edge_length_m > 0.0 else poly_len
    d_start = eff_len * t
    d_end = max(0.0, eff_len - d_start)
    return best_proj_lat, best_proj_lon, t, d_start, d_end, best_d


def _point_at_t(geometry: list[list[float]], t: float) -> list[float]:
    if not geometry:
        return [0.0, 0.0]
    if len(geometry) == 1:
        return [float(geometry[0][0]), float(geometry[0][1])]
    clamped = max(0.0, min(1.0, t))
    cum, total = _edge_cum_lengths(geometry)
    if total <= 1e-9:
        return [float(geometry[0][0]), float(geometry[0][1])]
    target_s = clamped * total
    for i in range(len(geometry) - 1):
        if target_s <= cum[i + 1] + 1e-9 or i == len(geometry) - 2:
            seg_len = cum[i + 1] - cum[i]
            local_t = 0.0 if seg_len <= 1e-9 else max(0.0, min(1.0, (target_s - cum[i]) / seg_len))
            lon1, lat1 = float(geometry[i][0]), float(geometry[i][1])
            lon2, lat2 = float(geometry[i + 1][0]), float(geometry[i + 1][1])
            p_lon = lon1 + local_t * _wrap_lon_delta_deg(lon2 - lon1)
            if p_lon > 180.0:
                p_lon -= 360.0
            elif p_lon < -180.0:
                p_lon += 360.0
            p_lat = lat1 + local_t * (lat2 - lat1)
            return [round(p_lon, 7), round(p_lat, 7)]
    return [float(geometry[-1][0]), float(geometry[-1][1])]


def slice_polyline_between(geometry: list[list[float]], t_start: float, t_end: float) -> list[list[float]]:
    """Slice directed polyline coordinates strictly between 0 <= t_start <= t_end <= 1."""
    if not geometry:
        return []
    ts = max(0.0, min(1.0, t_start))
    te = max(ts, min(1.0, t_end))
    if len(geometry) == 1 or abs(te - ts) <= 1e-9:
        return [_point_at_t(geometry, ts)]
    cum, total = _edge_cum_lengths(geometry)
    if total <= 1e-9:
        return [[float(geometry[0][0]), float(geometry[0][1])]]
    s_start = ts * total
    s_end = te * total
    out: list[list[float]] = [_point_at_t(geometry, ts)]
    for i in range(1, len(geometry) - 1):
        if s_start + 1e-6 < cum[i] < s_end - 1e-6:
            pt = [round(float(geometry[i][0]), 7), round(float(geometry[i][1]), 7)]
            if abs(out[-1][0] - pt[0]) > 1e-7 or abs(out[-1][1] - pt[1]) > 1e-7:
                out.append(pt)
    end_pt = _point_at_t(geometry, te)
    if abs(out[-1][0] - end_pt[0]) > 1e-7 or abs(out[-1][1] - end_pt[1]) > 1e-7:
        out.append(end_pt)
    return out


def edge_segment_cost(
    graph: RoadGraph,
    edge_id: str,
    length_m: float,
    *,
    cost_mode: CostMode,
    delay_multipliers: dict[str, float],
) -> tuple[float, float, float]:
    """Return (cost_in_mode_unit, distance_m, travel_time_s) for a partial or full edge."""
    e = graph.edges[edge_id]
    d = max(0.0, float(length_m))
    speed_mps = max(1.0, e.speed_limit_kph / 3.6)
    mult = max(1.0, delay_multipliers.get(edge_id, 1.0))
    tt_s = (d / speed_mps) * mult
    cost = d if cost_mode == "distance" else tt_s
    return cost, d, tt_s


def resolve_snap_access_candidates(
    graph: RoadGraph,
    lat: float,
    lon: float,
    *,
    max_snap_distance_m: float,
    snapped_node_id: str | None = None,
    snapped_edge_id: str | None = None,
    snapped_node_distance_m: float | None = None,
    snapped_edge_distance_m: float | None = None,
    search_complete: bool | None = None,
    snap_status: str | None = None,
) -> list[SnapAccess]:
    """Resolve exact node or directed-edge SnapAccess candidates for a coordinate.

    Rules:
    - If snap metadata is not provided, runs `snap_coord_to_graph` (read-only).
    - Prefers the closer of node vs edge projection; never blindly substitutes `from_node`/`to_node`.
    - When edge-snapped on a corridor shared by opposite directed edges (bidirectional roads),
      returns all tied nearest directed edges within 1 mm tolerance so vehicles can legally use
      the matching direction without ever reversing a one-way edge.
    """
    if snap_status is None:
        snap = snap_coord_to_graph(graph, lat, lon, max_snap_distance_m=max_snap_distance_m)
        if snap.status != "SNAPPED" or not snap.search_complete:
            return []
        snapped_node_id = snap.snapped_node_id
        snapped_edge_id = snap.snapped_edge_id
        snapped_node_distance_m = snap.snapped_node_distance_m
        snapped_edge_distance_m = snap.snapped_edge_distance_m
    elif snap_status != "SNAPPED" or not search_complete:
        return []

    node_cand: SnapAccess | None = None
    node_d = math.inf
    if snapped_node_id is not None and snapped_node_id in graph.nodes:
        nd = graph.nodes[snapped_node_id]
        node_d = haversine_m(lon, lat, nd.lon, nd.lat)
        if snapped_node_distance_m is not None:
            node_d = min(node_d, float(snapped_node_distance_m)) if math.isfinite(node_d) else float(snapped_node_distance_m)
        node_cand = SnapAccess(
            kind="node",
            lat=nd.lat,
            lon=nd.lon,
            node_id=snapped_node_id,
            snap_distance_m=round(node_d, 2),
        )

    edge_cands: list[SnapAccess] = []
    best_edge_d = math.inf
    if snapped_edge_id is not None and snapped_edge_id in graph.edges:
        e0 = graph.edges[snapped_edge_id]
        p_lat, p_lon, t, d_start, d_end, d_perp = project_point_onto_polyline(
            lat, lon, e0.geometry, e0.length_m
        )
        best_edge_d = d_perp
        # Check exact coincident opposite-direction edge on bidirectional corridors.
        pair_ids: list[str] = [snapped_edge_id]
        for eid in sorted(graph.edges.keys()):
            if eid == snapped_edge_id:
                continue
            cand = graph.edges[eid]
            if cand.from_node == e0.to_node and cand.to_node == e0.from_node:
                _, _, _, _, _, cand_d = project_point_onto_polyline(lat, lon, cand.geometry, cand.length_m)
                if cand_d <= best_edge_d + 0.01:
                    pair_ids.append(eid)
        for eid in sorted(pair_ids):
            ec = graph.edges[eid]
            pl, po, et, ds, de, dp = project_point_onto_polyline(lat, lon, ec.geometry, ec.length_m)
            if et <= 1e-6:
                nd = graph.nodes[ec.from_node]
                edge_cands.append(
                    SnapAccess(
                        kind="node",
                        lat=nd.lat,
                        lon=nd.lon,
                        node_id=ec.from_node,
                        snap_distance_m=round(dp, 2),
                    )
                )
            elif et >= 1.0 - 1e-6:
                nd = graph.nodes[ec.to_node]
                edge_cands.append(
                    SnapAccess(
                        kind="node",
                        lat=nd.lat,
                        lon=nd.lon,
                        node_id=ec.to_node,
                        snap_distance_m=round(dp, 2),
                    )
                )
            else:
                edge_cands.append(
                    SnapAccess(
                        kind="edge",
                        lat=pl,
                        lon=po,
                        edge_id=eid,
                        edge_t=et,
                        dist_from_start_m=ds,
                        dist_to_end_m=de,
                        snap_distance_m=round(dp, 2),
                    )
                )

    if node_cand is not None and not edge_cands:
        return [node_cand]
    if edge_cands and node_cand is None:
        return edge_cands
    if node_cand is None and not edge_cands:
        return []
    # Prefer node when effectively at the node (within 0.5 m of closest edge projection).
    if node_d <= best_edge_d + 0.5:
        return [node_cand]  # type: ignore[list-item]
    return edge_cands


@dataclass(frozen=True)
class ReverseDijkstraResult:
    shelter_id: str
    destination_node_id: str
    costs: dict[str, float]
    next_edge: dict[str, str]
    explored_nodes: int
    complete: bool
    limit_reached: bool
    limit_reason: str | None = None


def reverse_dijkstra_from_shelter(
    graph: RoadGraph,
    shelter_id: str,
    dest_node_id: str,
    *,
    cost_mode: CostMode,
    blocked_edges: set[str],
    delay_multipliers: dict[str, float],
    max_expansions: int,
    deadline_monotonic: float | None = None,
) -> ReverseDijkstraResult:
    """Compute exact shortest directed forward routes FROM all reachable nodes TO `dest_node_id`.

    Traverses `graph.in_adj` backwards so every reconstructed path `(u -> ... -> dest)`
    strictly obeys directed one-way edges and `blocked_edges`.
    """
    if dest_node_id not in graph.nodes:
        return ReverseDijkstraResult(
            shelter_id=shelter_id,
            destination_node_id=dest_node_id,
            costs={},
            next_edge={},
            explored_nodes=0,
            complete=True,
            limit_reached=False,
        )

    costs: dict[str, float] = {dest_node_id: 0.0}
    next_edge: dict[str, str] = {}
    # Heap tuple: (cost, hops, node_id) for strict determinism independent of dict order.
    heap: list[tuple[float, int, str]] = [(0.0, 0, dest_node_id)]
    closed: set[str] = set()
    explored = 0
    limit_reached = False
    limit_reason: str | None = None

    while heap:
        if explored >= max_expansions:
            limit_reached = True
            limit_reason = f"max_graph_expansions ({max_expansions}) reached for shelter '{shelter_id}'."
            break
        if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
            limit_reached = True
            limit_reason = f"max_computation_ms exceeded during routing for shelter '{shelter_id}'."
            break

        cur_cost, cur_hops, v = heapq.heappop(heap)
        if v in closed:
            continue
        closed.add(v)
        explored += 1

        # Traverse incoming edges in deterministic sorted order.
        for eid in sorted(graph.in_adj.get(v, ())):
            if eid in blocked_edges:
                continue
            edge = graph.edges[eid]
            u = edge.from_node
            if u in closed:
                continue
            if cost_mode == "distance":
                step = edge.length_m
            else:
                speed_mps = max(1.0, edge.speed_limit_kph / 3.6)
                mult = max(1.0, delay_multipliers.get(eid, 1.0))
                step = (edge.length_m / speed_mps) * mult
            if not math.isfinite(step) or step < 0.0:
                continue
            new_cost = cur_cost + step
            old_cost = costs.get(u, math.inf)
            if new_cost < old_cost - 1e-12 or (
                abs(new_cost - old_cost) <= 1e-12 and (u not in next_edge or eid < next_edge[u])
            ):
                costs[u] = new_cost
                next_edge[u] = eid
                heapq.heappush(heap, (new_cost, cur_hops + 1, u))

    return ReverseDijkstraResult(
        shelter_id=shelter_id,
        destination_node_id=dest_node_id,
        costs=costs,
        next_edge=next_edge,
        explored_nodes=explored,
        complete=not limit_reached,
        limit_reached=limit_reached,
        limit_reason=limit_reason,
    )


def reconstruct_forward_route(
    graph: RoadGraph,
    tree: ReverseDijkstraResult,
    origin_node_id: str,
    *,
    delay_multipliers: dict[str, float],
    uncertain_edges: set[str],
    max_geometry_points: int = 250,
) -> tuple[list[str], list[str], list[list[float]], bool, float, float | None, str, int] | None:
    """Reconstruct exact forward route from `origin_node_id` to `tree.destination_node_id`.

    Returns:
      (edge_ids, node_ids, geometry, downsampled, distance_m, travel_time_s, speed_prov, uncertain_edge_count)
    or None if unreachable.
    """
    if origin_node_id not in tree.costs:
        return None
    if origin_node_id == tree.destination_node_id:
        n = graph.nodes[origin_node_id]
        return ([], [origin_node_id], [[round(n.lon, 7), round(n.lat, 7)]], False, 0.0, 0.0, "UNAVAILABLE", 0)

    edge_ids: list[str] = []
    node_ids: list[str] = [origin_node_id]
    raw_geom: list[list[float]] = []
    cur = origin_node_id
    visited_guard: set[str] = {origin_node_id}
    dist_m = 0.0
    tt_s = 0.0
    any_estimated_speed = False
    unc_count = 0

    while cur != tree.destination_node_id:
        eid = tree.next_edge.get(cur)
        if eid is None:
            return None
        e = graph.edges[eid]
        nxt = e.to_node
        if nxt in visited_guard:
            return None
        visited_guard.add(nxt)
        edge_ids.append(eid)
        node_ids.append(nxt)
        dist_m += e.length_m
        speed_mps = max(1.0, e.speed_limit_kph / 3.6)
        mult = max(1.0, delay_multipliers.get(eid, 1.0))
        tt_s += (e.length_m / speed_mps) * mult
        if e.speed_limit_status != "verified":
            any_estimated_speed = True
        if eid in uncertain_edges:
            unc_count += 1
        for pt in e.geometry:
            if not raw_geom or abs(raw_geom[-1][0] - pt[0]) > 1e-7 or abs(raw_geom[-1][1] - pt[1]) > 1e-7:
                raw_geom.append([float(pt[0]), float(pt[1])])
        cur = nxt

    downsampled = False
    if len(raw_geom) > max_geometry_points and max_geometry_points >= 2:
        downsampled = True
        step = (len(raw_geom) - 1) / (max_geometry_points - 1)
        geom = [raw_geom[int(round(i * step))] for i in range(max_geometry_points - 1)] + [raw_geom[-1]]
    else:
        geom = raw_geom

    speed_prov = "ESTIMATED" if any_estimated_speed else "DERIVED"
    return (
        edge_ids,
        node_ids,
        geom,
        downsampled,
        round(dist_m, 2),
        round(tt_s, 2),
        speed_prov,
        unc_count,
    )


def _append_geom_dedup(dst: list[list[float]], pts: list[list[float]]) -> None:
    for pt in pts:
        p = [round(float(pt[0]), 7), round(float(pt[1]), 7)]
        if not dst or abs(dst[-1][0] - p[0]) > 1e-7 or abs(dst[-1][1] - p[1]) > 1e-7:
            dst.append(p)


def _downsample_geom(raw_geom: list[list[float]], max_geometry_points: int) -> tuple[list[list[float]], bool]:
    if len(raw_geom) > max_geometry_points and max_geometry_points >= 2:
        step = (len(raw_geom) - 1) / (max_geometry_points - 1)
        geom = [raw_geom[int(round(i * step))] for i in range(max_geometry_points - 1)] + [raw_geom[-1]]
        return geom, True
    return raw_geom, False


@dataclass(frozen=True)
class DirectedAccessRoute:
    origin: SnapAccess
    destination: SnapAccess
    edge_ids: list[str]
    node_ids: list[str]
    geometry: list[list[float]]
    geometry_downsampled: bool
    distance_m: float
    estimated_cost: float
    estimated_travel_time_s: float
    speed_provenance: str
    uncertain_edge_count: int
    partial_origin_distance_m: float
    partial_destination_distance_m: float
    explored_nodes: int
    routing_complete: bool


def evaluate_directed_access_cost(
    graph: RoadGraph,
    orig: SnapAccess,
    dest: SnapAccess,
    tree: ReverseDijkstraResult | None,
    *,
    cost_mode: CostMode,
    blocked_edges: set[str],
    delay_multipliers: dict[str, float],
) -> float | None:
    """Compute exact directed route cost from `orig` to `dest` without reversing any edge."""
    if orig.kind == "edge" and (orig.edge_id is None or orig.edge_id in blocked_edges):
        return None
    if dest.kind == "edge" and (dest.edge_id is None or dest.edge_id in blocked_edges):
        return None

    best_cost: float | None = None

    # Same directed edge checks (NEVER reverse an edge when orig.edge_t > dest.edge_t).
    if orig.kind == "edge" and dest.kind == "edge" and orig.edge_id == dest.edge_id:
        eid = orig.edge_id
        assert eid is not None and orig.edge_t is not None and dest.edge_t is not None
        if abs(orig.edge_t - dest.edge_t) <= 1e-7:
            return 0.0
        if orig.edge_t < dest.edge_t:
            part_len = max(0.0, dest.dist_from_start_m - orig.dist_from_start_m)
            c, _, _ = edge_segment_cost(
                graph, eid, part_len, cost_mode=cost_mode, delay_multipliers=delay_multipliers
            )
            best_cost = c

    # Network path via valid downstream exit (orig.to_node) -> tree -> valid upstream entry (dest.from_node).
    if tree is not None:
        start_node = orig.node_id if orig.kind == "node" else graph.edges[orig.edge_id].to_node  # type: ignore[index]
        dest_node = dest.node_id if dest.kind == "node" else graph.edges[dest.edge_id].from_node  # type: ignore[index]
        if start_node is not None and dest_node is not None and tree.destination_node_id == dest_node:
            if start_node in tree.costs:
                c_exit = 0.0
                if orig.kind == "edge" and orig.edge_id is not None:
                    c_exit, _, _ = edge_segment_cost(
                        graph, orig.edge_id, orig.dist_to_end_m,
                        cost_mode=cost_mode, delay_multipliers=delay_multipliers,
                    )
                c_entry = 0.0
                if dest.kind == "edge" and dest.edge_id is not None:
                    c_entry, _, _ = edge_segment_cost(
                        graph, dest.edge_id, dest.dist_from_start_m,
                        cost_mode=cost_mode, delay_multipliers=delay_multipliers,
                    )
                cand_cost = c_exit + tree.costs[start_node] + c_entry
                if best_cost is None or cand_cost < best_cost:
                    best_cost = cand_cost

    return best_cost


def reconstruct_directed_access_route(
    graph: RoadGraph,
    orig: SnapAccess,
    dest: SnapAccess,
    tree: ReverseDijkstraResult | None,
    *,
    cost_mode: CostMode,
    blocked_edges: set[str],
    delay_multipliers: dict[str, float],
    uncertain_edges: set[str],
    max_geometry_points: int = 250,
) -> DirectedAccessRoute | None:
    """Reconstruct exact physically directed route between node or edge-snapped access points."""
    if orig.kind == "edge" and (orig.edge_id is None or orig.edge_id in blocked_edges):
        return None
    if dest.kind == "edge" and (dest.edge_id is None or dest.edge_id in blocked_edges):
        return None

    # 1. Check direct same-edge route (zero-distance or strictly forward orig.t < dest.t).
    direct_route: DirectedAccessRoute | None = None
    if orig.kind == "edge" and dest.kind == "edge" and orig.edge_id == dest.edge_id:
        eid = orig.edge_id
        assert eid is not None and orig.edge_t is not None and dest.edge_t is not None
        e = graph.edges[eid]
        if abs(orig.edge_t - dest.edge_t) <= 1e-7:
            pt = [round(orig.lon, 7), round(orig.lat, 7)]
            return DirectedAccessRoute(
                origin=orig,
                destination=dest,
                edge_ids=[],
                node_ids=[],
                geometry=[pt],
                geometry_downsampled=False,
                distance_m=0.0,
                estimated_cost=0.0,
                estimated_travel_time_s=0.0,
                speed_provenance="UNAVAILABLE",
                uncertain_edge_count=0,
                partial_origin_distance_m=0.0,
                partial_destination_distance_m=0.0,
                explored_nodes=0,
                routing_complete=True,
            )
        if orig.edge_t < dest.edge_t:
            part_len = max(0.0, dest.dist_from_start_m - orig.dist_from_start_m)
            c, d_m, tt_s = edge_segment_cost(
                graph, eid, part_len, cost_mode=cost_mode, delay_multipliers=delay_multipliers
            )
            raw_g = slice_polyline_between(e.geometry, orig.edge_t, dest.edge_t)
            geom, ds = _downsample_geom(raw_g, max_geometry_points)
            prov = "ESTIMATED" if e.speed_limit_status != "verified" else "DERIVED"
            direct_route = DirectedAccessRoute(
                origin=orig,
                destination=dest,
                edge_ids=[eid],
                node_ids=[],
                geometry=geom,
                geometry_downsampled=ds,
                distance_m=round(d_m, 2),
                estimated_cost=round(c, 2),
                estimated_travel_time_s=round(tt_s, 2),
                speed_provenance=prov,
                uncertain_edge_count=1 if eid in uncertain_edges else 0,
                partial_origin_distance_m=round(d_m, 2),
                partial_destination_distance_m=0.0,
                explored_nodes=0,
                routing_complete=True,
            )

    # 2. Check network route via downstream exit node -> reverse-Dijkstra tree -> upstream entry node.
    net_route: DirectedAccessRoute | None = None
    if tree is not None:
        start_node = orig.node_id if orig.kind == "node" else graph.edges[orig.edge_id].to_node  # type: ignore[index]
        dest_node = dest.node_id if dest.kind == "node" else graph.edges[dest.edge_id].from_node  # type: ignore[index]
        if (
            start_node is not None
            and dest_node is not None
            and tree.destination_node_id == dest_node
            and start_node in tree.costs
        ):
            rec = reconstruct_forward_route(
                graph,
                tree,
                start_node,
                delay_multipliers=delay_multipliers,
                uncertain_edges=uncertain_edges,
                max_geometry_points=100_000,  # downsample once after stitching partials
            )
            if rec is not None:
                mid_eids, mid_nids, mid_geom, _, mid_dist, mid_tt, _, _ = rec
                edge_ids: list[str] = []
                raw_geom: list[list[float]] = []
                dist_total = 0.0
                tt_total = 0.0
                cost_total = 0.0
                partial_o = 0.0
                partial_d = 0.0

                if orig.kind == "edge" and orig.edge_id is not None and orig.edge_t is not None:
                    c_o, d_o, t_o = edge_segment_cost(
                        graph, orig.edge_id, orig.dist_to_end_m,
                        cost_mode=cost_mode, delay_multipliers=delay_multipliers,
                    )
                    edge_ids.append(orig.edge_id)
                    _append_geom_dedup(raw_geom, slice_polyline_between(graph.edges[orig.edge_id].geometry, orig.edge_t, 1.0))
                    dist_total += d_o
                    tt_total += t_o
                    cost_total += c_o
                    partial_o = d_o

                edge_ids.extend(mid_eids)
                _append_geom_dedup(raw_geom, mid_geom)
                dist_total += mid_dist
                tt_total += float(mid_tt or 0.0)
                cost_total += mid_dist if cost_mode == "distance" else float(mid_tt or 0.0)

                if dest.kind == "edge" and dest.edge_id is not None and dest.edge_t is not None:
                    c_d, d_d, t_d = edge_segment_cost(
                        graph, dest.edge_id, dest.dist_from_start_m,
                        cost_mode=cost_mode, delay_multipliers=delay_multipliers,
                    )
                    edge_ids.append(dest.edge_id)
                    _append_geom_dedup(raw_geom, slice_polyline_between(graph.edges[dest.edge_id].geometry, 0.0, dest.edge_t))
                    dist_total += d_d
                    tt_total += t_d
                    cost_total += c_d
                    partial_d = d_d

                if not edge_ids:
                    # Zero-distance node-to-node route.
                    pt = [round(orig.lon, 7), round(orig.lat, 7)]
                    net_route = DirectedAccessRoute(
                        origin=orig,
                        destination=dest,
                        edge_ids=[],
                        node_ids=mid_nids,
                        geometry=[pt],
                        geometry_downsampled=False,
                        distance_m=0.0,
                        estimated_cost=0.0,
                        estimated_travel_time_s=0.0,
                        speed_provenance="UNAVAILABLE",
                        uncertain_edge_count=0,
                        partial_origin_distance_m=0.0,
                        partial_destination_distance_m=0.0,
                        explored_nodes=tree.explored_nodes,
                        routing_complete=tree.complete,
                    )
                else:
                    seen_eids = set(edge_ids)
                    any_est = any(graph.edges[e_id].speed_limit_status != "verified" for e_id in seen_eids)
                    unc_cnt = sum(1 for e_id in seen_eids if e_id in uncertain_edges)
                    geom, ds = _downsample_geom(raw_geom, max_geometry_points)
                    net_route = DirectedAccessRoute(
                        origin=orig,
                        destination=dest,
                        edge_ids=edge_ids,
                        node_ids=mid_nids,
                        geometry=geom,
                        geometry_downsampled=ds,
                        distance_m=round(dist_total, 2),
                        estimated_cost=round(cost_total, 2),
                        estimated_travel_time_s=round(tt_total, 2),
                        speed_provenance="ESTIMATED" if any_est else "DERIVED",
                        uncertain_edge_count=unc_cnt,
                        partial_origin_distance_m=round(partial_o, 2),
                        partial_destination_distance_m=round(partial_d, 2),
                        explored_nodes=tree.explored_nodes,
                        routing_complete=tree.complete,
                    )

    if direct_route is None:
        return net_route
    if net_route is None:
        return direct_route
    return direct_route if direct_route.estimated_cost <= net_route.estimated_cost else net_route
