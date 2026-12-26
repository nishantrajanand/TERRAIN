"""Pydantic schemas for Step 4: Traffic Intelligence & Simulation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

RoadClass = Literal[
    "motorway",
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "residential",
    "minor",
    "unclassified",
    "living_street",
    "service",
    "motorway_link",
    "trunk_link",
    "primary_link",
    "secondary_link",
    "tertiary_link",
    "unknown",
]

VehicleType = Literal["car", "motorcycle", "bus", "truck", "emergency"]
DemandLevel = Literal["low", "medium", "high", "custom"]
SignalState = Literal["green", "yellow", "red"]
RoutingMode = Literal["travel_time", "shortest_path"]
CongestionLevel = Literal["free", "moderate", "heavy", "severe"]
SimStatus = Literal["idle", "running", "paused", "completed", "stopped"]
DataQualityFlag = Literal["verified", "estimated", "simulated"]


class VehicleTypeSpec(BaseModel):
    vehicle_type: VehicleType
    length_m: float = Field(..., gt=0)
    width_m: float = Field(..., gt=0)
    height_m: float = Field(..., gt=0)
    max_speed_mps: float = Field(..., gt=0)
    accel_mps2: float = Field(..., gt=0)
    decel_mps2: float = Field(..., gt=0)
    min_gap_m: float = Field(..., ge=0.5)
    color_hex: str


class RoadNodeModel(BaseModel):
    id: str
    lat: float
    lon: float
    in_degree: int = 0
    out_degree: int = 0
    is_intersection: bool = False
    has_signal: bool = False
    signal_source: DataQualityFlag = "simulated"
    component_id: int = 0


class RoadEdgeModel(BaseModel):
    id: str
    from_node: str
    to_node: str
    osm_id: int | None = None
    name: str | None = None
    road_class: str = "unknown"
    geometry: list[list[float]] = Field(..., description="[lon, lat] polyline coordinates")
    length_m: float = Field(..., gt=0)
    lanes: int = Field(..., ge=1)
    lanes_status: DataQualityFlag = "estimated"
    speed_limit_kph: float = Field(..., gt=0)
    speed_limit_status: DataQualityFlag = "estimated"
    direction: Literal["forward", "reverse", "bidirectional_fwd", "bidirectional_rev"] = "forward"
    is_oneway: bool = False
    is_bridge: bool = False
    is_tunnel: bool = False
    capacity_vph: float = Field(..., gt=0)
    source: str = "OpenFreeMap (OpenMapTiles)"
    provenance: str = "OSM geometry with documented default speed/lane estimates where untagged."


class TrafficNetworkInputRoad(BaseModel):
    id: str
    osm_id: int | None = None
    name: str | None = None
    category: str | None = None
    feature_class: str | None = None
    geometry_type: str = "LineString"
    coordinates: list[list[float]] = Field(default_factory=list)
    lanes: int | None = None
    maxspeed: str | None = None
    oneway: str | None = None
    is_bridge: bool = False
    is_tunnel: bool = False
    source: str = "OpenFreeMap (OpenMapTiles)"
    tags: dict[str, Any] = Field(default_factory=dict)


class TrafficNetworkBuildRequest(BaseModel):
    location_name: str | None = None
    roads: list[TrafficNetworkInputRoad] = Field(default_factory=list)
    bridges: list[TrafficNetworkInputRoad] = Field(default_factory=list)


class TrafficNetworkSummary(BaseModel):
    built: bool = False
    location_name: str | None = None
    node_count: int = 0
    edge_count: int = 0
    intersection_count: int = 0
    signalized_intersection_count: int = 0
    total_length_km: float = 0.0
    oneway_edge_count: int = 0
    bridge_edge_count: int = 0
    connected_components: int = 0
    largest_component_nodes: int = 0
    verified_speed_edges: int = 0
    estimated_speed_edges: int = 0
    verified_lane_edges: int = 0
    estimated_lane_edges: int = 0
    road_class_counts: dict[str, int] = Field(default_factory=dict)
    source: str = "OpenFreeMap (OpenMapTiles)"
    signal_note: str = "Traffic signal timings are simulated (not live real-world timings)."
    warnings: list[str] = Field(default_factory=list)


class RouteRequest(BaseModel):
    origin_node: str
    destination_node: str
    mode: RoutingMode = "travel_time"
    restricted_edges: list[str] = Field(default_factory=list)
    use_live_congestion: bool = False


class RouteResponse(BaseModel):
    reachable: bool
    origin_node: str
    destination_node: str
    mode: RoutingMode
    edge_ids: list[str] = Field(default_factory=list)
    node_ids: list[str] = Field(default_factory=list)
    geometry: list[list[float]] = Field(default_factory=list)
    total_length_m: float = 0.0
    estimated_travel_time_s: float = 0.0
    message: str


class IntersectionSignalState(BaseModel):
    intersection_id: str
    lat: float
    lon: float
    phase_a_state: SignalState
    phase_b_state: SignalState
    cycle_remaining_s: float
    queue_length: int = 0
    avg_wait_s: float = 0.0
    throughput: int = 0
    timing_source: DataQualityFlag = "simulated"


class VehicleStateSnapshot(BaseModel):
    id: str
    vehicle_type: VehicleType
    status: Literal["moving", "queued", "stopped_signal", "completed"]
    current_edge_id: str
    current_road_name: str
    origin_node: str
    destination_node: str
    lat: float
    lon: float
    heading_deg: float
    speed_mps: float
    speed_kph: float
    waiting_s: float
    travel_time_s: float
    remaining_distance_m: float
    eta_s: float
    route_edge_ids: list[str] = Field(default_factory=list)
    route_geometry: list[list[float]] | None = None


class RoadTrafficSnapshot(BaseModel):
    edge_id: str
    name: str
    road_class: str
    geometry: list[list[float]]
    length_m: float
    lanes: int
    speed_limit_kph: float
    vehicle_count: int
    avg_speed_kph: float
    density_vpk: float
    capacity_vph: float
    utilization: float
    congestion_level: CongestionLevel
    queue_length: int
    is_oneway: bool


class SimulationStartRequest(BaseModel):
    demand_level: DemandLevel = "medium"
    custom_vehicle_count: int | None = Field(default=None, ge=1, le=300)
    max_active_vehicles: int = Field(default=120, ge=5, le=260)
    duration_s: float = Field(default=600.0, ge=30.0, le=7200.0)
    step_size_s: float = Field(default=0.5, ge=0.1, le=2.0)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    signal_green_s: float = Field(default=22.0, ge=6.0, le=90.0)
    signal_yellow_s: float = Field(default=3.0, ge=2.0, le=10.0)
    vehicle_mix: dict[VehicleType, float] | None = None


class SimulationStepRequest(BaseModel):
    steps: int = Field(default=1, ge=1, le=60)


class SimulationOverviewMetrics(BaseModel):
    active_vehicles: int = 0
    total_generated_vehicles: int = 0
    completed_vehicles: int = 0
    avg_speed_kph: float = 0.0
    avg_travel_time_s: float = 0.0
    avg_wait_s: float = 0.0
    congested_edge_count: int = 0
    total_flow_vph: float = 0.0
    congestion_ratio: float = 0.0
    max_queue_length: int = 0


class SimulationStateResponse(BaseModel):
    status: SimStatus
    engine: Literal["native", "sumo"] = "native"
    data_label: Literal["simulated"] = "simulated"
    sim_time_s: float = 0.0
    duration_s: float = 600.0
    step_size_s: float = 0.5
    seed: int = 42
    demand_level: DemandLevel = "medium"
    overview: SimulationOverviewMetrics = Field(default_factory=SimulationOverviewMetrics)
    vehicles: list[VehicleStateSnapshot] = Field(default_factory=list)
    roads: list[RoadTrafficSnapshot] = Field(default_factory=list)
    intersections: list[IntersectionSignalState] = Field(default_factory=list)
    notice: str = "Simulated traffic — not live real-world traffic."


class TrafficAnalyticsPoint(BaseModel):
    sim_time_s: float
    avg_speed_kph: float
    active_vehicles: int
    completed_vehicles: int
    traffic_flow_vph: float
    congestion_ratio: float
    avg_travel_time_s: float
    avg_wait_s: float
    max_queue_length: int


class TrafficAnalyticsResponse(BaseModel):
    data_label: Literal["simulated"] = "simulated"
    status: SimStatus
    sim_time_s: float
    seed: int
    demand_level: DemandLevel
    overview: SimulationOverviewMetrics
    history: list[TrafficAnalyticsPoint] = Field(default_factory=list)
    congestion_distribution: dict[CongestionLevel, int] = Field(default_factory=dict)
    vehicle_type_distribution: dict[VehicleType, int] = Field(default_factory=dict)
    top_congested_roads: list[RoadTrafficSnapshot] = Field(default_factory=list)
    top_queue_intersections: list[IntersectionSignalState] = Field(default_factory=list)
    notice: str = "All metrics are calculated directly from simulated engine outputs."


class SumoAvailability(BaseModel):
    available: bool = False
    sumo_path: str | None = None
    sumo_gui_path: str | None = None
    netconvert_path: str | None = None
    message: str


class TrafficStatusResponse(BaseModel):
    module: str = "traffic"
    active_engine: Literal["native", "sumo"] = "native"
    sumo: SumoAvailability
    network_built: bool = False
    network_summary: TrafficNetworkSummary | None = None
    simulation_status: SimStatus = "idle"
    sim_time_s: float = 0.0
    approved_ai_tools: list[str] = Field(default_factory=list)
    data_label: Literal["simulated"] = "simulated"


class TrafficAIQueryRequest(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=600)
    use_ollama: bool = True


class TrafficAIQueryResponse(BaseModel):
    tool_called: str
    used_ollama: bool = False
    data_label: Literal["simulated"] = "simulated"
    summary: str
    tool_result: dict[str, Any] = Field(default_factory=dict)
