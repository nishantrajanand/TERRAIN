import { apiRequest } from "@/services/apiClient";
import type {
  FireDiagnosticsResponse,
  FireExposureSummary,
  FireHeatResponse,
  FireScenarioConfig,
  FireSpreadResponse,
  FireStateResponse,
} from "@/types/fire";

export interface FirePointInputPayload {
  id: string;
  name?: string | null;
  category?: string | null;
  center_lat: number;
  center_lon: number;
  tags?: Record<string, unknown>;
}

export interface FireLineInputPayload {
  id: string;
  name?: string | null;
  category?: string | null;
  coordinates: [number, number][];
}

export interface FirePolygonInputPayload {
  id: string;
  name?: string | null;
  category?: string | null;
  tags?: Record<string, unknown>;
  coordinates: [number, number][];
}

export interface FirePreparePayload {
  buildings: FirePointInputPayload[];
  roads: FireLineInputPayload[];
  vegetation_polygons: FirePolygonInputPayload[];
  water_polygons: FirePolygonInputPayload[];
  fetch_dem?: boolean;
}

export function configureFireScenario(scenarioId: string, config: Partial<FireScenarioConfig>) {
  return apiRequest<FireDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/configure`,
    { method: "POST", body: JSON.stringify(config) },
  );
}

export function validateFireScenario(scenarioId: string) {
  return apiRequest<FireDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/validate`,
    { method: "POST" },
  );
}

export function prepareFireGrid(scenarioId: string, payload: FirePreparePayload) {
  return apiRequest<FireDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/prepare`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function runFireScreening(scenarioId: string, maxSteps = 20) {
  return apiRequest<FireStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/run?max_steps=${maxSteps}`,
    { method: "POST" },
  );
}

export function stepFireScreening(scenarioId: string) {
  return apiRequest<FireStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/step`,
    { method: "POST" },
  );
}

export function resetFireScreening(scenarioId: string) {
  return apiRequest<FireStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/reset`,
    { method: "POST" },
  );
}

export function fetchFireState(scenarioId: string) {
  return apiRequest<FireStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/state`,
  );
}

export function fetchFireSpread(scenarioId: string, maxCells = 1200) {
  return apiRequest<FireSpreadResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/spread?max_cells=${maxCells}`,
  );
}

export function fetchFireHeat(scenarioId: string, maxCells = 1200) {
  return apiRequest<FireHeatResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/heat?max_cells=${maxCells}`,
  );
}

export function evaluateFireExposure(
  scenarioId: string,
  payload: { buildings: FirePointInputPayload[]; roads: FirePointInputPayload[] },
) {
  return apiRequest<FireExposureSummary>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/exposure`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function fetchFireDiagnostics(scenarioId: string) {
  return apiRequest<FireDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/fire/diagnostics`,
  );
}
