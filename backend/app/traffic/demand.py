"""Vehicle type specifications and deterministic OD demand generation."""

from __future__ import annotations

import random
from dataclasses import dataclass

from app.schemas.traffic import DemandLevel, RouteResponse, VehicleType, VehicleTypeSpec
from app.traffic.road_graph import RoadGraph
from app.traffic.routing import find_route

VEHICLE_SPECS: dict[VehicleType, VehicleTypeSpec] = {
    "car": VehicleTypeSpec(
        vehicle_type="car",
        length_m=4.4,
        width_m=1.85,
        height_m=1.5,
        max_speed_mps=16.5,  # ~59 km/h urban cap (clamped by edge speed limit)
        accel_mps2=2.2,
        decel_mps2=3.6,
        min_gap_m=2.5,
        color_hex="#2563eb",
    ),
    "motorcycle": VehicleTypeSpec(
        vehicle_type="motorcycle",
        length_m=2.2,
        width_m=0.85,
        height_m=1.25,
        max_speed_mps=15.0,
        accel_mps2=2.9,
        decel_mps2=4.2,
        min_gap_m=1.6,
        color_hex="#0d9488",
    ),
    "bus": VehicleTypeSpec(
        vehicle_type="bus",
        length_m=11.0,
        width_m=2.55,
        height_m=3.1,
        max_speed_mps=12.5,
        accel_mps2=1.1,
        decel_mps2=2.6,
        min_gap_m=3.5,
        color_hex="#d97706",
    ),
    "truck": VehicleTypeSpec(
        vehicle_type="truck",
        length_m=8.5,
        width_m=2.45,
        height_m=3.2,
        max_speed_mps=13.0,
        accel_mps2=1.0,
        decel_mps2=2.4,
        min_gap_m=3.5,
        color_hex="#64748b",
    ),
    "emergency": VehicleTypeSpec(
        vehicle_type="emergency",
        length_m=5.6,
        width_m=2.15,
        height_m=2.3,
        max_speed_mps=21.0,
        accel_mps2=3.1,
        decel_mps2=4.5,
        min_gap_m=2.2,
        color_hex="#dc2626",
    ),
}

DEFAULT_VEHICLE_MIX: dict[VehicleType, float] = {
    "car": 0.62,
    "motorcycle": 0.22,
    "bus": 0.06,
    "truck": 0.07,
    "emergency": 0.03,
}

DEMAND_TARGET_ACTIVE: dict[DemandLevel, int] = {
    "low": 28,
    "medium": 68,
    "high": 120,
    "custom": 60,
}


@dataclass
class TripDemand:
    vehicle_type: VehicleType
    origin_node: str
    destination_node: str
    route: RouteResponse


def resolve_target_vehicles(
    demand_level: DemandLevel,
    custom_count: int | None,
    max_active_vehicles: int,
    graph: RoadGraph,
) -> int:
    if len(graph.largest_component_nodes) < 2 or len(graph.edges) < 2:
        return 0
    raw = custom_count if (demand_level == "custom" and custom_count is not None) else DEMAND_TARGET_ACTIVE[demand_level]
    # Scale sensibly for very small road graphs so roads don't gridlock instantly.
    network_cap = max(8, min(max_active_vehicles, len(graph.edges) // 2))
    return max(1, min(raw, max_active_vehicles, network_cap))


def pick_vehicle_type(
    rng: random.Random,
    vehicle_mix: dict[VehicleType, float] | None = None,
) -> VehicleType:
    mix = vehicle_mix or DEFAULT_VEHICLE_MIX
    items = [(vt, max(0.0, float(w))) for vt, w in mix.items() if vt in VEHICLE_SPECS]
    total = sum(w for _, w in items)
    if total <= 0:
        return "car"
    r = rng.random() * total
    acc = 0.0
    for vt, w in items:
        acc += w
        if r <= acc:
            return vt
    return items[-1][0]


def sample_valid_trip(
    graph: RoadGraph,
    rng: random.Random,
    *,
    vehicle_mix: dict[VehicleType, float] | None = None,
    max_attempts: int = 10,
) -> TripDemand | None:
    """Sample a deterministic origin-destination trip strictly on connected road nodes."""
    nodes = graph.largest_component_nodes
    if len(nodes) < 2:
        return None

    for _ in range(max_attempts):
        origin = rng.choice(nodes)
        dest = rng.choice(nodes)
        if origin == dest:
            continue
        route = find_route(graph, origin, dest, mode="travel_time", max_expansions=2500)
        if route.reachable and len(route.edge_ids) >= 1 and route.total_length_m >= 40.0:
            vtype = pick_vehicle_type(rng, vehicle_mix)
            return TripDemand(
                vehicle_type=vtype,
                origin_node=origin,
                destination_node=dest,
                route=route,
            )
    return None
