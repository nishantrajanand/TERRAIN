import { apiRequest } from "@/services/apiClient";
import type {
  EarthquakeBuildingsResponse,
  EarthquakeDiagnosticsResponse,
  EarthquakeInfrastructureResponse,
  EarthquakeLayerCoverage,
  EarthquakeProvenanceResponse,
  EarthquakeScenarioConfig,
  EarthquakeShakingResponse,
  EarthquakeStateResponse,
} from "@/types/earthquake";

export interface EqBuildingPayload {
  id: string;
  name?: string | null;
  category?: string | null;
  building_type?: string | null;
  center_lat: number;
  center_lon: number;
  height_m?: number | null;
  height_source?: string | null;
  levels?: number | null;
  tags?: Record<string, unknown>;
}

export interface EqInfraPayload {
  id: string;
  name?: string | null;
  layer: "roads" | "bridges" | "railways" | "facilities" | "other";
  category?: string | null;
  center_lat: number;
  center_lon: number;
}

export interface EqPreparePayload {
  buildings: EqBuildingPayload[];
  infrastructure: EqInfraPayload[];
  building_coverage?: EarthquakeLayerCoverage;
  infrastructure_coverage?: Record<string, EarthquakeLayerCoverage>;
}

export function configureEarthquakeScenario(scenarioId: string, config: Partial<EarthquakeScenarioConfig>) {
  return apiRequest<EarthquakeDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/configure`,
    { method: "POST", body: JSON.stringify(config) },
  );
}

export function prepareEarthquakeGrid(scenarioId: string, payload: EqPreparePayload) {
  return apiRequest<EarthquakeDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/prepare`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function runEarthquakeScreening(scenarioId: string, maxSteps = 20) {
  return apiRequest<EarthquakeStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/run?max_steps=${maxSteps}`,
    { method: "POST" },
  );
}

export function stepEarthquakeScreening(scenarioId: string) {
  return apiRequest<EarthquakeStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/step`,
    { method: "POST" },
  );
}

export function resetEarthquakeScreening(scenarioId: string) {
  return apiRequest<EarthquakeStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/reset`,
    { method: "POST" },
  );
}

export function fetchEarthquakeState(scenarioId: string) {
  return apiRequest<EarthquakeStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/state`,
  );
}

export function fetchEarthquakeShaking(scenarioId: string, maxCells = 1200) {
  return apiRequest<EarthquakeShakingResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/shaking?max_cells=${maxCells}`,
  );
}

export function fetchEarthquakeBuildings(scenarioId: string) {
  return apiRequest<EarthquakeBuildingsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/buildings`,
  );
}

export function fetchEarthquakeInfrastructure(scenarioId: string) {
  return apiRequest<EarthquakeInfrastructureResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/infrastructure`,
  );
}

export function fetchEarthquakeDiagnostics(scenarioId: string) {
  return apiRequest<EarthquakeDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/diagnostics`,
  );
}

export function fetchEarthquakeProvenance(scenarioId: string) {
  return apiRequest<EarthquakeProvenanceResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/earthquake/provenance`,
  );
}
