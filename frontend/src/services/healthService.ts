import { apiRequest } from "@/services/apiClient";
import type { HealthResponse } from "@/types/api";

export function fetchSystemHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/health");
}
