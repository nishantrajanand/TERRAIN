import { apiRequest } from "@/services/apiClient";
import type {
  DisasterAIQueryResponse,
  DisasterEvent,
  DisasterScenarioCreatePayload,
  DisasterScenarioRecord,
  DisasterScenarioTypeMeta,
  DisasterStatusResponse,
  DisasterValidationResult,
} from "@/types/disaster";

export function fetchDisasterStatus(): Promise<DisasterStatusResponse> {
  return apiRequest<DisasterStatusResponse>("/disaster/status");
}

export function fetchDisasterScenarioTypes(): Promise<DisasterScenarioTypeMeta[]> {
  return apiRequest<DisasterScenarioTypeMeta[]>("/disaster/scenario-types");
}

export function fetchDisasterScenarios(locationName?: string | null): Promise<DisasterScenarioRecord[]> {
  const qs = locationName ? `?location_name=${encodeURIComponent(locationName)}` : "";
  return apiRequest<DisasterScenarioRecord[]>(`/disaster/scenarios${qs}`);
}

export function createDisasterScenario(payload: DisasterScenarioCreatePayload): Promise<DisasterScenarioRecord> {
  return apiRequest<DisasterScenarioRecord>("/disaster/scenarios", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteDisasterScenario(scenarioId: string): Promise<void> {
  return apiRequest<void>(`/disaster/scenarios/${encodeURIComponent(scenarioId)}`, {
    method: "DELETE",
  });
}

export function validateDisasterScenario(scenarioId: string): Promise<DisasterValidationResult> {
  return apiRequest<DisasterValidationResult>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/validate`,
    { method: "POST" },
  );
}

export function runDisasterLifecycleAction(
  scenarioId: string,
  action: "start" | "pause" | "resume" | "step" | "reset" | "stop",
): Promise<DisasterScenarioRecord> {
  return apiRequest<DisasterScenarioRecord>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/${action}`,
    { method: "POST" },
  );
}

export function fetchDisasterEvents(scenarioId: string, limit = 50): Promise<DisasterEvent[]> {
  return apiRequest<DisasterEvent[]>(
    `/disaster/scenarios/${encodeURIComponent(scenarioId)}/events?limit=${limit}`,
  );
}

export function queryDisasterAI(payload: {
  prompt: string;
  scenarioId?: string | null;
  useOllama?: boolean;
}): Promise<DisasterAIQueryResponse> {
  return apiRequest<DisasterAIQueryResponse>("/disaster/ai/query", {
    method: "POST",
    body: JSON.stringify({
      prompt: payload.prompt,
      scenario_id: payload.scenarioId ?? null,
      use_ollama: payload.useOllama ?? true,
    }),
  });
}
