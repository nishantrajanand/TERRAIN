import { apiRequest } from "@/services/apiClient";
import type {
  FloodDiagnosticsResponse,
  FloodExposureSummary,
  FloodExtentResponse,
  FloodFlowResponse,
  FloodScenarioConfig,
  FloodStateResponse,
} from "@/types/flood";

export interface ExposureFeaturePayload {
  id: string;
  name?: string | null;
  category?: string | null;
  center_lat: number;
  center_lon: number;
}

export function configureFloodScenario(scenarioId: string, config: Partial<FloodScenarioConfig>) {
  return apiRequest<FloodDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/configure`,
    { method: "POST", body: JSON.stringify(config) },
  );
}

export function prepareFloodTerrain(scenarioId: string) {
  return apiRequest<FloodDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/prepare-terrain`,
    { method: "POST" },
  );
}

export function runFloodScreening(scenarioId: string, maxSteps = 20) {
  return apiRequest<FloodStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/run?max_steps=${maxSteps}`,
    { method: "POST" },
  );
}

export function stepFloodScreening(scenarioId: string) {
  return apiRequest<FloodStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/step`,
    { method: "POST" },
  );
}

export function resetFloodScreening(scenarioId: string) {
  return apiRequest<FloodStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/reset`,
    { method: "POST" },
  );
}

export function fetchFloodState(scenarioId: string) {
  return apiRequest<FloodStateResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/state`,
  );
}

export function fetchFloodExtent(scenarioId: string, maxCells = 1200) {
  return apiRequest<FloodExtentResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/extent?max_cells=${maxCells}`,
  );
}

export function fetchFloodFlow(scenarioId: string, maxVectors = 220) {
  return apiRequest<FloodFlowResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/flow?max_vectors=${maxVectors}`,
  );
}

export function evaluateFloodExposure(
  scenarioId: string,
  payload: { buildings: ExposureFeaturePayload[]; roads: ExposureFeaturePayload[] },
) {
  return apiRequest<FloodExposureSummary>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/exposure`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export function fetchFloodDiagnostics(scenarioId: string) {
  return apiRequest<FloodDiagnosticsResponse>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/flood/diagnostics`,
  );
}
