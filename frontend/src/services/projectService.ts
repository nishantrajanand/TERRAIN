import { apiRequest } from "@/services/apiClient";
import type { ProjectListResponse } from "@/types/api";

export function fetchProjects(): Promise<ProjectListResponse> {
  return apiRequest<ProjectListResponse>("/projects");
}
