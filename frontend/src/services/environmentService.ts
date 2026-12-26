import { apiRequest } from "@/services/apiClient";
import type {
  EnvironmentAIQueryResponse,
  EnvironmentAnalyticsResponse,
  EnvironmentStatusResponse,
} from "@/types/environment";

export function fetchEnvironmentStatus(): Promise<EnvironmentStatusResponse> {
  return apiRequest<EnvironmentStatusResponse>("/environment/status");
}

export function fetchEnvironmentAnalytics(
  lat: number,
  lon: number,
  locationName?: string | null,
): Promise<EnvironmentAnalyticsResponse> {
  const params = new URLSearchParams({
    lat: lat.toFixed(4),
    lon: lon.toFixed(4),
  });
  if (locationName) params.set("location_name", locationName);
  return apiRequest<EnvironmentAnalyticsResponse>(
    `/environment/analytics?${params.toString()}`,
  );
}

export function queryEnvironmentAI(payload: {
  prompt: string;
  lat: number;
  lon: number;
  locationName?: string | null;
  useOllama?: boolean;
}): Promise<EnvironmentAIQueryResponse> {
  return apiRequest<EnvironmentAIQueryResponse>("/environment/ai/query", {
    method: "POST",
    body: JSON.stringify({
      prompt: payload.prompt,
      lat: payload.lat,
      lon: payload.lon,
      location_name: payload.locationName ?? null,
      use_ollama: payload.useOllama ?? true,
    }),
  });
}
