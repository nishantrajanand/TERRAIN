export type VehicleType = "car" | "motorcycle" | "bus" | "truck" | "emergency";
export type DemandLevel = "low" | "medium" | "high" | "custom";
export type SignalState = "green" | "yellow" | "red";
export type CongestionLevel = "free" | "moderate" | "heavy" | "severe";
export type SimStatus = "idle" | "running" | "paused" | "completed" | "stopped";
export type PlaybackSpeed = 0.5 | 1 | 2 | 5 | 10;

export interface SumoAvailability {
  available: boolean;
  sumo_path: string | null;
  sumo_gui_path: string | null;
  netconvert_path: string | null;
  message: string;
}

export interface TrafficNetworkSummary {
  built: boolean;
  location_name: string | null;
  node_count: number;
  edge_count: number;
  intersection_count: number;
  signalized_intersection_count: number;
  total_length_km: number;
  oneway_edge_count: number;
  bridge_edge_count: number;
  connected_components: number;
  largest_component_nodes: number;
  verified_speed_edges: number;
  estimated_speed_edges: number;
  verified_lane_edges: number;
  estimated_lane_edges: number;
  road_class_counts: Record<string, number>;
  source: string;
  signal_note: string;
  warnings: string[];
}

export interface TrafficStatusResponse {
  module: string;
  active_engine: "native" | "sumo";
  sumo: SumoAvailability;
  network_built: boolean;
  network_summary: TrafficNetworkSummary | null;
  simulation_status: SimStatus;
  sim_time_s: number;
  approved_ai_tools: string[];
  data_label: "simulated";
}

export interface RouteResponse {
  reachable: boolean;
  origin_node: string;
  destination_node: string;
  mode: "travel_time" | "shortest_path";
  edge_ids: string[];
  node_ids: string[];
  geometry: [number, number][];
  total_length_m: number;
  estimated_travel_time_s: number;
  message: string;
}

export interface IntersectionSignalState {
  intersection_id: string;
  lat: number;
  lon: number;
  phase_a_state: SignalState;
  phase_b_state: SignalState;
  cycle_remaining_s: number;
  queue_length: number;
  avg_wait_s: number;
  throughput: number;
  timing_source: "simulated" | "verified" | "estimated";
}

export interface VehicleStateSnapshot {
  id: string;
  vehicle_type: VehicleType;
  status: "moving" | "queued" | "stopped_signal" | "completed";
  current_edge_id: string;
  current_road_name: string;
  origin_node: string;
  destination_node: string;
  lat: number;
  lon: number;
  heading_deg: number;
  speed_mps: number;
  speed_kph: number;
  waiting_s: number;
  travel_time_s: number;
  remaining_distance_m: number;
  eta_s: number;
  route_edge_ids: string[];
  route_geometry?: [number, number][] | null;
}

export interface RoadTrafficSnapshot {
  edge_id: string;
  name: string;
  road_class: string;
  geometry: [number, number][];
  length_m: number;
  lanes: number;
  speed_limit_kph: number;
  vehicle_count: number;
  avg_speed_kph: number;
  density_vpk: number;
  capacity_vph: number;
  utilization: number;
  congestion_level: CongestionLevel;
  queue_length: number;
  is_oneway: boolean;
}

export interface SimulationOverviewMetrics {
  active_vehicles: number;
  total_generated_vehicles: number;
  completed_vehicles: number;
  avg_speed_kph: number;
  avg_travel_time_s: number;
  avg_wait_s: number;
  congested_edge_count: number;
  total_flow_vph: number;
  congestion_ratio: number;
  max_queue_length: number;
}

export interface SimulationStateResponse {
  status: SimStatus;
  engine: "native" | "sumo";
  data_label: "simulated";
  sim_time_s: number;
  duration_s: number;
  step_size_s: number;
  seed: number;
  demand_level: DemandLevel;
  overview: SimulationOverviewMetrics;
  vehicles: VehicleStateSnapshot[];
  roads: RoadTrafficSnapshot[];
  intersections: IntersectionSignalState[];
  notice: string;
}

export interface TrafficAnalyticsPoint {
  sim_time_s: number;
  avg_speed_kph: number;
  active_vehicles: number;
  completed_vehicles: number;
  traffic_flow_vph: number;
  congestion_ratio: number;
  avg_travel_time_s: number;
  avg_wait_s: number;
  max_queue_length: number;
}

export interface TrafficAnalyticsResponse {
  data_label: "simulated";
  status: SimStatus;
  sim_time_s: number;
  seed: number;
  demand_level: DemandLevel;
  overview: SimulationOverviewMetrics;
  history: TrafficAnalyticsPoint[];
  congestion_distribution: Record<CongestionLevel, number>;
  vehicle_type_distribution: Record<VehicleType, number>;
  top_congested_roads: RoadTrafficSnapshot[];
  top_queue_intersections: IntersectionSignalState[];
  notice: string;
}

export interface TrafficAIQueryResponse {
  tool_called: string;
  used_ollama: boolean;
  data_label: "simulated";
  summary: string;
  tool_result: Record<string, unknown>;
}
