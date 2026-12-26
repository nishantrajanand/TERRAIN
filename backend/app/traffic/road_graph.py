"""Directed road network graph construction from real OSM/OpenFreeMap geometry."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field

from app.schemas.traffic import (
    RoadEdgeModel,
    RoadNodeModel,
    TrafficNetworkInputRoad,
    TrafficNetworkSummary,
)

# Non-drivable classes excluded from the vehicular road graph.
_EXCLUDED_CLASSES = {
    "footway",
    "path",
    "cycleway",
    "steps",
    "pedestrian",
    "ferry",
    "aerialway",
    "cable_car",
    "railway",
    "transit",
    "bridleway",
    "corridor",
    "track",
}

# Documented conservative default speed limits (km/h) & lane counts ONLY when untagged.
_DEFAULT_SPEED_KPH: dict[str, float] = {
    "motorway": 90.0,
    "motorway_link": 60.0,
    "trunk": 70.0,
    "trunk_link": 50.0,
    "primary": 55.0,
    "primary_link": 40.0,
    "secondary": 45.0,
    "secondary_link": 35.0,
    "tertiary": 40.0,
    "tertiary_link": 30.0,
    "residential": 30.0,
    "minor": 30.0,
    "unclassified": 30.0,
    "living_street": 15.0,
    "service": 20.0,
}

_DEFAULT_LANES: dict[str, int] = {
    "motorway": 3,
    "motorway_link": 1,
    "trunk": 2,
    "trunk_link": 1,
    "primary": 2,
    "primary_link": 1,
    "secondary": 2,
    "secondary_link": 1,
    "tertiary": 1,
    "tertiary_link": 1,
    "residential": 1,
    "minor": 1,
    "unclassified": 1,
    "living_street": 1,
    "service": 1,
}

_LANE_CAPACITY_VPH: dict[str, float] = {
    "motorway": 1850.0,
    "trunk": 1500.0,
    "primary": 1150.0,
    "secondary": 900.0,
    "tertiary": 750.0,
    "residential": 520.0,
    "minor": 500.0,
    "unclassified": 500.0,
    "living_street": 250.0,
    "service": 300.0,
}


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi * 0.5) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam * 0.5) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def polyline_length_m(coords: list[list[float]]) -> float:
    total = 0.0
    for i in range(len(coords) - 1):
        total += haversine_m(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
    return total


def initial_bearing_deg(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlam = math.radians(lon2 - lon1)
    y = math.sin(dlam) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlam)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _parse_maxspeed_kph(raw: str | None) -> float | None:
    if not raw:
        return None
    s = str(raw).strip().lower()
    m = re.search(r"(\d+(?:\.\d+)?)", s)
    if not m:
        return None
    val = float(m.group(1))
    if "mph" in s:
        val *= 1.60934
    if 5.0 <= val <= 160.0:
        return round(val, 1)
    return None


def _node_key(lon: float, lat: float) -> str:
    # 5 decimal places ≈ 1.1 m snapping tolerance for shared topological vertices.
    return f"n:{lat:.5f}:{lon:.5f}"


def _edge_capacity(road_class: str, lanes: int) -> float:
    base = _LANE_CAPACITY_VPH.get(road_class, _LANE_CAPACITY_VPH.get(road_class.replace("_link", ""), 600.0))
    return round(base * max(1, lanes), 1)


@dataclass
class RoadGraph:
    """Directed graph supporting O(1) lookup, adjacency, and component metadata."""

    location_name: str | None = None
    nodes: dict[str, RoadNodeModel] = field(default_factory=dict)
    edges: dict[str, RoadEdgeModel] = field(default_factory=dict)
    out_adj: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    in_adj: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    largest_component_nodes: list[str] = field(default_factory=list)
    connected_components: int = 0
    warnings: list[str] = field(default_factory=list)

    def edge_heading_deg(self, edge: RoadEdgeModel, at_start: bool = True) -> float:
        g = edge.geometry
        if len(g) < 2:
            return 0.0
        if at_start:
            return initial_bearing_deg(g[0][0], g[0][1], g[1][0], g[1][1])
        return initial_bearing_deg(g[-2][0], g[-2][1], g[-1][0], g[-1][1])

    def summary(self) -> TrafficNetworkSummary:
        cls_counts: Counter[str] = Counter()
        total_len = 0.0
        oneway_count = 0
        bridge_count = 0
        ver_speed = 0
        est_speed = 0
        ver_lanes = 0
        est_lanes = 0
        for e in self.edges.values():
            cls_counts[e.road_class] += 1
            total_len += e.length_m
            if e.is_oneway:
                oneway_count += 1
            if e.is_bridge:
                bridge_count += 1
            if e.speed_limit_status == "verified":
                ver_speed += 1
            else:
                est_speed += 1
            if e.lanes_status == "verified":
                ver_lanes += 1
            else:
                est_lanes += 1

        intersections = sum(1 for n in self.nodes.values() if n.is_intersection)
        signalized = sum(1 for n in self.nodes.values() if n.has_signal)

        return TrafficNetworkSummary(
            built=len(self.edges) > 0,
            location_name=self.location_name,
            node_count=len(self.nodes),
            edge_count=len(self.edges),
            intersection_count=intersections,
            signalized_intersection_count=signalized,
            total_length_km=round(total_len / 1000.0, 2),
            oneway_edge_count=oneway_count,
            bridge_edge_count=bridge_count,
            connected_components=self.connected_components,
            largest_component_nodes=len(self.largest_component_nodes),
            verified_speed_edges=ver_speed,
            estimated_speed_edges=est_speed,
            verified_lane_edges=ver_lanes,
            estimated_lane_edges=est_lanes,
            road_class_counts=dict(cls_counts),
            warnings=list(self.warnings),
        )


def build_road_graph(
    roads: list[TrafficNetworkInputRoad],
    *,
    bridges: list[TrafficNetworkInputRoad] | None = None,
    location_name: str | None = None,
) -> RoadGraph:
    """Build a topology-preserving directed road graph without inventing false crossings."""
    graph = RoadGraph(location_name=location_name)
    all_inputs = list(roads) + (list(bridges) if bridges else [])
    if not all_inputs:
        graph.warnings.append("No road features provided to build the traffic graph.")
        return graph

    # 1. Clean & filter vehicular roads; count vertex sharing to split ONLY at true shared vertices.
    cleaned_ways: list[tuple[TrafficNetworkInputRoad, str, list[list[float]]]] = []
    vertex_way_count: Counter[str] = Counter()

    for r in all_inputs:
        if r.geometry_type != "LineString" or len(r.coordinates) < 2:
            continue
        cls = str(r.category or r.feature_class or "unknown").strip().lower()
        if cls in _EXCLUDED_CLASSES:
            continue
        if str(r.tags.get("class") or "").lower() in _EXCLUDED_CLASSES:
            continue
        pts: list[list[float]] = []
        for p in r.coordinates:
            if len(p) < 2:
                continue
            lon, lat = float(p[0]), float(p[1])
            if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                continue
            if pts and abs(pts[-1][0] - lon) < 1e-7 and abs(pts[-1][1] - lat) < 1e-7:
                continue
            pts.append([round(lon, 6), round(lat, 6)])
        if len(pts) < 2:
            continue
        # Count distinct vertex keys touched by this way (bridge ways only share endpoints).
        unique_keys = {_node_key(pt[0], pt[1]) for pt in pts}
        if r.is_bridge:
            # Do not connect elevated bridge interiors to ground roads underneath!
            vertex_way_count[_node_key(pts[0][0], pts[0][1])] += 1
            vertex_way_count[_node_key(pts[-1][0], pts[-1][1])] += 1
        else:
            for k in unique_keys:
                vertex_way_count[k] += 1
        cleaned_ways.append((r, cls, pts))

    if not cleaned_ways:
        graph.warnings.append("No drivable vehicular roads found in the supplied features.")
        return graph

    # 2. Split ways into directed graph edges strictly at endpoints or shared topological vertices.
    seen_segment_keys: set[tuple[str, str, int | None, int]] = set()
    edge_idx = 0

    def ensure_node(lon: float, lat: float) -> str:
        nid = _node_key(lon, lat)
        if nid not in graph.nodes:
            graph.nodes[nid] = RoadNodeModel(id=nid, lat=round(lat, 6), lon=round(lon, 6))
        return nid

    def add_directed_edge(
        r: TrafficNetworkInputRoad,
        cls: str,
        seg: list[list[float]],
        direction_tag: str,
        is_oneway: bool,
        sub_i: int,
    ) -> None:
        nonlocal edge_idx
        length_m = polyline_length_m(seg)
        if length_m < 3.0:
            return
        u = ensure_node(seg[0][0], seg[0][1])
        v = ensure_node(seg[-1][0], seg[-1][1])
        if u == v:
            return
        dedup_key = (u, v, r.osm_id, round(length_m) if r.osm_id is None else sub_i)
        if dedup_key in seen_segment_keys:
            return
        seen_segment_keys.add(dedup_key)

        raw_speed = _parse_maxspeed_kph(r.maxspeed or str(r.tags.get("maxspeed") or ""))
        if raw_speed is not None:
            speed_kph = raw_speed
            speed_status = "verified"
        else:
            speed_kph = _DEFAULT_SPEED_KPH.get(cls, 35.0)
            speed_status = "estimated"

        if isinstance(r.lanes, int) and 1 <= r.lanes <= 12:
            lanes = r.lanes
            lanes_status = "verified"
        else:
            lanes = _DEFAULT_LANES.get(cls, 1)
            lanes_status = "estimated"

        # If one-way road shares total lanes vs two-way split, keep >= 1 lane per direction.
        dir_lanes = max(1, lanes if is_oneway else (lanes + 1) // 2) if lanes_status == "verified" else lanes
        edge_idx += 1
        eid = f"e:{r.id}:{sub_i}:{direction_tag}"
        edge = RoadEdgeModel(
            id=eid,
            from_node=u,
            to_node=v,
            osm_id=r.osm_id,
            name=r.name or f"{cls.replace('_', ' ').title()} Road",
            road_class=cls,
            geometry=seg,
            length_m=round(length_m, 2),
            lanes=dir_lanes,
            lanes_status=lanes_status,  # type: ignore[arg-type]
            speed_limit_kph=speed_kph,
            speed_limit_status=speed_status,  # type: ignore[arg-type]
            direction=direction_tag,  # type: ignore[arg-type]
            is_oneway=is_oneway,
            is_bridge=r.is_bridge,
            is_tunnel=r.is_tunnel,
            capacity_vph=_edge_capacity(cls, dir_lanes),
            source=r.source,
            provenance=(
                f"speed:{speed_status}, lanes:{lanes_status}, "
                f"oneway:{'yes' if is_oneway else 'no'}, bridge:{'yes' if r.is_bridge else 'no'}"
            ),
        )
        graph.edges[eid] = edge
        graph.out_adj[u].append(eid)
        graph.in_adj[v].append(eid)

    for r, cls, pts in cleaned_ways:
        # Split strictly at endpoints or shared non-bridge vertices.
        segments: list[list[float]] = []
        current: list[list[float]] = [pts[0]]
        sub_segs: list[list[list[float]]] = []
        for i in range(1, len(pts)):
            current.append(pts[i])
            is_last = i == len(pts) - 1
            if is_last or (not r.is_bridge and vertex_way_count[_node_key(pts[i][0], pts[i][1])] > 1):
                if len(current) >= 2:
                    sub_segs.append(current)
                current = [pts[i]]
        del segments

        oneway_val = str(r.oneway or r.tags.get("oneway") or "").strip().lower()
        is_roundabout = str(r.tags.get("junction") or "").lower() == "roundabout"
        if oneway_val in {"yes", "1", "true"} or is_roundabout:
            for si, seg in enumerate(sub_segs):
                add_directed_edge(r, cls, seg, "forward", True, si)
        elif oneway_val == "-1":
            for si, seg in enumerate(sub_segs):
                add_directed_edge(r, cls, list(reversed(seg)), "reverse", True, si)
        else:
            for si, seg in enumerate(sub_segs):
                add_directed_edge(r, cls, seg, "bidirectional_fwd", False, si)
                add_directed_edge(r, cls, list(reversed(seg)), "bidirectional_rev", False, si)

    # 3. Compute node degrees & identify intersections / signalized junctions.
    for nid, node in graph.nodes.items():
        node.out_degree = len(graph.out_adj.get(nid, ()))
        node.in_degree = len(graph.in_adj.get(nid, ()))
        total_deg = node.out_degree + node.in_degree
        # Distinct neighboring nodes prevent 2-way dead-end streets from looking like intersections.
        neighbors = {graph.edges[eid].to_node for eid in graph.out_adj.get(nid, ())} | {
            graph.edges[eid].from_node for eid in graph.in_adj.get(nid, ())
        }
        node.is_intersection = len(neighbors) >= 3 or total_deg >= 5
        # Signalize major intersections conservatively (clearly marked simulated).
        if node.is_intersection and len(neighbors) >= 3:
            connected_classes = {
                graph.edges[eid].road_class
                for eid in (*graph.in_adj.get(nid, ()), *graph.out_adj.get(nid, ()))
            }
            if connected_classes & {"primary", "secondary", "tertiary", "trunk", "motorway"} or len(neighbors) >= 4:
                node.has_signal = True
                node.signal_source = "simulated"

    # 4. Find weakly connected components so demand spawning stays strictly on connected roads.
    undirected: dict[str, set[str]] = defaultdict(set)
    for e in graph.edges.values():
        undirected[e.from_node].add(e.to_node)
        undirected[e.to_node].add(e.from_node)

    visited: set[str] = set()
    components: list[list[str]] = []
    for nid in graph.nodes:
        if nid in visited:
            continue
        comp: list[str] = []
        q = deque([nid])
        visited.add(nid)
        while q:
            cur = q.popleft()
            comp.append(cur)
            for nb in undirected.get(cur, ()):
                if nb not in visited:
                    visited.add(nb)
                    q.append(nb)
        components.append(comp)

    components.sort(key=len, reverse=True)
    for cid, comp in enumerate(components):
        for nid in comp:
            graph.nodes[nid].component_id = cid

    graph.connected_components = len(components)
    if components:
        # Keep only nodes with at least one outgoing edge inside the largest component.
        graph.largest_component_nodes = sorted(
            nid for nid in components[0] if graph.out_adj.get(nid)
        )

    if len(components) > 1:
        graph.warnings.append(
            f"Road network has {len(components)} disconnected components; trips spawn inside the largest component ({len(graph.largest_component_nodes)} traversable nodes)."
        )
    if not any(e.speed_limit_status == "verified" for e in graph.edges.values()):
        graph.warnings.append(
            "Source road tiles did not include explicit maxspeed tags; speed limits use documented class defaults (estimated)."
        )
    if not any(e.lanes_status == "verified" for e in graph.edges.values()):
        graph.warnings.append(
            "Source road tiles did not include explicit lane counts; lanes use documented class defaults (estimated)."
        )

    return graph
