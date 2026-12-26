import { useCallback, useEffect, useState } from "react";
import { fetchSystemHealth } from "@/services/healthService";
import { fetchProjects } from "@/services/projectService";
import type { HealthResponse, ProjectListResponse } from "@/types/api";

export interface SystemStatusState {
  health: HealthResponse | null;
  projects: ProjectListResponse | null;
  backendReachable: boolean;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function useSystemStatus(): SystemStatusState {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [projects, setProjects] = useState<ProjectListResponse | null>(null);
  const [backendReachable, setBackendReachable] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthData, projectData] = await Promise.all([
        fetchSystemHealth(),
        fetchProjects(),
      ]);
      setHealth(healthData);
      setProjects(projectData);
      setBackendReachable(true);
    } catch (err) {
      setHealth(null);
      setProjects(null);
      setBackendReachable(false);
      setError(
        err instanceof Error
          ? err.message
          : "Unable to reach TERRAIN backend API.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { health, projects, backendReachable, loading, error, refresh };
}
