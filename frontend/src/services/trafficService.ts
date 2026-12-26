import { apiRequest } from "@/services/apiClient";
import type { AreaDataResponse, VectorFeature } from "@/types/geography";
import type {
  DemandLevel,
  RouteResponse,
  SimulationStateResponse,
  TrafficAIQueryResponse,
  TrafficAnalyticsResponse,
  TrafficNetworkSummary,
  TrafficStatusResponse,
} from "@/types/traffic";

function toRoadInput(f: VectorFeature) {
  return {
    id: f.id,
    osm_id: f.osm_id,
    name: f.name,
    category: f.category,
    feature_class: f.feature_class,
    geometry_type: f.geometry_type,
    coordinates: f.coordinates,
    lanes: f.lanes,
    maxspeed: f.maxspeed,
    oneway: f.oneway,
    is_bridge: f.is_bridge,
    is_tunnel: f.is_tunnel,
    source: f.source,
    tags: f.tags ?? {},
  };
}

export function fetchTrafficStatus(): Promise<TrafficStatusResponse> {
  return apiRequest<TrafficStatusResponse>("/traffic/status");
}

export function buildTrafficNetwork(
  areaData: AreaDataResponse,
  locationName?: string | null,
): Promise<TrafficNetworkSummary> {
  return apiRequest<TrafficNetworkSummary>("/traffic/network/build", {
    method: "POST",
    body: JSON.stringify({
      location_name: locationName ?? null,
      roads: areaData.roads.slice(0, 2200).map(toRoadInput),
      bridges: areaData.bridges.slice(0, 300).map(toRoadInput),
    }),
  });
}

export function fetchTrafficNetworkSummary(): Promise<TrafficNetworkSummary> {
  return apiRequest<TrafficNetworkSummary>("/traffic/network/summary");
}

export function computeTrafficRoute(payload: {
  origin_node: string;
  destination_node: string;
  mode?: "travel_time" | "shortest_path";
  restricted_edges?: string[];
  use_live_congestion?: boolean;
}): Promise<RouteResponse> {
  return apiRequest<RouteResponse>("/traffic/route", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function startTrafficSimulation(payload: {
  demand_level: DemandLevel;
  custom_vehicle_count?: number;
  max_active_vehicles?: number;
  duration_s?: number;
  step_size_s?: number;
  seed?: number;
}): Promise<SimulationStateResponse> {
  return apiRequest<SimulationStateResponse>("/traffic/simulation/start", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function pauseTrafficSimulation(): Promise<SimulationStateResponse> {
  return apiRequest<SimulationStateResponse>("/traffic/simulation/pause", {
    method: "POST",
  });
}

export function resumeTrafficSimulation(): Promise<SimulationStateResponse> {
  return apiRequest<SimulationStateResponse>("/traffic/simulation/resume", {
    method: "POST",
  });
}

export function stopTrafficSimulation(): Promise<SimulationStateResponse> {
  return apiRequest<SimulationStateResponse>("/traffic/simulation/stop", {
    method: "POST",
  });
}

export function stepTrafficSimulation(steps = 1): Promise<SimulationStateResponse> {
  return apiRequest<SimulationStateResponse>("/traffic/simulation/step", {
    method: "POST",
    body: JSON.stringify({ steps }),
  });
}

export function resetTrafficSimulation(): Promise<SimulationStateResponse> {
  return apiRequest<SimulationStateResponse>("/traffic/simulation/reset", {
    method: "POST",
  });
}

export function fetchTrafficSimulationState(
  includeRoutes = false,
): Promise<SimulationStateResponse> {
  return apiRequest<SimulationStateResponse>(
    `/traffic/simulation/state?include_routes=${includeRoutes ? "true" : "false"}`,
  );
}

export function fetchTrafficAnalytics(): Promise<TrafficAnalyticsResponse> {
  return apiRequest<TrafficAnalyticsResponse>("/traffic/analytics");
}

export function queryTrafficAI(
  prompt: string,
  useOllama = true,
): Promise<TrafficAIQueryResponse> {
  return apiRequest<TrafficAIQueryResponse>("/traffic/ai/query", {
    method: "POST",
    body: JSON.stringify({ prompt, use_ollama: useOllama }),
  });
}
