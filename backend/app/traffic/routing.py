"""Local A* / Dijkstra directed routing engine over TERRAIN RoadGraph."""

from __future__ import annotations

import heapq
import math
from typing import Callable

from app.schemas.traffic import RouteResponse, RoutingMode
from app.traffic.road_graph import RoadGraph, haversine_m

# Max admissible free-flow speed for geographic A* heuristic (130 km/h ≈ 36.11 m/s).
_HEURISTIC_MAX_SPEED_MPS = 130.0 / 3.6


def find_route(
    graph: RoadGraph,
    origin_node: str,
    destination_node: str,
    *,
    mode: RoutingMode = "travel_time",
    restricted_edges: set[str] | None = None,
    edge_delay_multiplier: Callable[[str], float] | None = None,
    max_expansions: int = 12_000,
) -> RouteResponse:
    """Compute a directed shortest-path or travel-time route using A*."""
    if origin_node not in graph.nodes:
        return RouteResponse(
            reachable=False,
            origin_node=origin_node,
            destination_node=destination_node,
            mode=mode,
            message=f"Origin node '{origin_node}' does not exist in the active road graph.",
        )
    if destination_node not in graph.nodes:
        return RouteResponse(
            reachable=False,
            origin_node=origin_node,
            destination_node=destination_node,
            mode=mode,
            message=f"Destination node '{destination_node}' does not exist in the active road graph.",
        )
    if origin_node == destination_node:
        n = graph.nodes[origin_node]
        return RouteResponse(
            reachable=True,
            origin_node=origin_node,
            destination_node=destination_node,
            mode=mode,
            node_ids=[origin_node],
            geometry=[[n.lon, n.lat]],
            total_length_m=0.0,
            estimated_travel_time_s=0.0,
            message="Origin and destination are the same node.",
        )

    blocked = restricted_edges or set()
    dest = graph.nodes[destination_node]

    def heuristic(nid: str) -> float:
        cur = graph.nodes[nid]
        d = haversine_m(cur.lon, cur.lat, dest.lon, dest.lat)
        if mode == "shortest_path":
            return d
        return d / _HEURISTIC_MAX_SPEED_MPS

    def edge_cost(eid: str) -> float:
        e = graph.edges[eid]
        if mode == "shortest_path":
            return e.length_m
        speed_mps = max(1.0, e.speed_limit_kph / 3.6)
        base_t = e.length_m / speed_mps
        mult = edge_delay_multiplier(eid) if edge_delay_multiplier else 1.0
        return base_t * max(1.0, mult)

    g_score: dict[str, float] = {origin_node: 0.0}
    prev: dict[str, tuple[str, str]] = {}  # node -> (prev_node, edge_id)
    heap: list[tuple[float, float, str]] = [(heuristic(origin_node), 0.0, origin_node)]
    closed: set[str] = set()
    expansions = 0

    while heap and expansions < max_expansions:
        _, cur_g, u = heapq.heappop(heap)
        if u in closed:
            continue
        if u == destination_node:
            break
        closed.add(u)
        expansions += 1

        for eid in graph.out_adj.get(u, ()):
            if eid in blocked:
                continue
            e = graph.edges[eid]
            v = e.to_node
            if v in closed:
                continue
            step = edge_cost(eid)
            if not math.isfinite(step) or step < 0:
                continue
            tentative = cur_g + step
            if tentative < g_score.get(v, math.inf):
                g_score[v] = tentative
                prev[v] = (u, eid)
                heapq.heappush(heap, (tentative + heuristic(v), tentative, v))

    if destination_node not in prev:
        return RouteResponse(
            reachable=False,
            origin_node=origin_node,
            destination_node=destination_node,
            mode=mode,
            message="No directed traversable route connects the selected origin and destination.",
        )

    edge_ids: list[str] = []
    node_ids: list[str] = [destination_node]
    cur = destination_node
    while cur != origin_node:
        pnode, peid = prev[cur]
        edge_ids.append(peid)
        node_ids.append(pnode)
        cur = pnode
    edge_ids.reverse()
    node_ids.reverse()

    geometry: list[list[float]] = []
    total_len = 0.0
    total_time = 0.0
    for eid in edge_ids:
        e = graph.edges[eid]
        total_len += e.length_m
        speed_mps = max(1.0, e.speed_limit_kph / 3.6)
        mult = edge_delay_multiplier(eid) if edge_delay_multiplier else 1.0
        total_time += (e.length_m / speed_mps) * max(1.0, mult)
        for pt in e.geometry:
            if not geometry or abs(geometry[-1][0] - pt[0]) > 1e-7 or abs(geometry[-1][1] - pt[1]) > 1e-7:
                geometry.append(pt)

    return RouteResponse(
        reachable=True,
        origin_node=origin_node,
        destination_node=destination_node,
        mode=mode,
        edge_ids=edge_ids,
        node_ids=node_ids,
        geometry=geometry,
        total_length_m=round(total_len, 2),
        estimated_travel_time_s=round(total_time, 2),
        message=f"Route found across {len(edge_ids)} segment(s) ({total_len / 1000.0:.2f} km).",
    )
