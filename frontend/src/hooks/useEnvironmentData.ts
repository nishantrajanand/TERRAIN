import { useCallback, useEffect, useState } from "react";
import {
  fetchEnvironmentAnalytics,
  fetchEnvironmentStatus,
} from "@/services/environmentService";
import type {
  EnvironmentAnalyticsResponse,
  EnvironmentLayerToggles,
  EnvironmentStatusResponse,
} from "@/types/environment";
import type { LocationResult } from "@/types/geography";

export interface UseEnvironmentDataResult {
  status: EnvironmentStatusResponse | null;
  analytics: EnvironmentAnalyticsResponse | null;
  loading: boolean;
  error: string | null;
  layerToggles: EnvironmentLayerToggles;
  selectedStationId: string | null;
  setLayerToggle: (key: keyof EnvironmentLayerToggles, value: boolean) => void;
  setSelectedStationId: (id: string | null) => void;
  refresh: () => Promise<void>;
}

export function useEnvironmentData(
  activeLocation: LocationResult | null,
): UseEnvironmentDataResult {
  const [status, setStatus] = useState<EnvironmentStatusResponse | null>(null);
  const [analytics, setAnalytics] = useState<EnvironmentAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedStationId, setSelectedStationId] = useState<string | null>(null);
  const [layerToggles, setLayerToggles] = useState<EnvironmentLayerToggles>({
    stations: true,
    heatGrid: false,
    windVectors: false,
    rainfall: false,
    noiseStations: true,
  });

  const setLayerToggle = useCallback(
    (key: keyof EnvironmentLayerToggles, value: boolean) => {
      setLayerToggles((prev) => ({ ...prev, [key]: value }));
    },
    [],
  );

  useEffect(() => {
    void fetchEnvironmentStatus()
      .then((res) => setStatus(res))
      .catch(() => {
        // Non-fatal if backend offline.
      });
  }, []);

  const refresh = useCallback(async () => {
    if (!activeLocation) {
      setAnalytics(null);
      setError(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetchEnvironmentAnalytics(
        activeLocation.lat,
        activeLocation.lon,
        activeLocation.name,
      );
      setAnalytics(res);
      setSelectedStationId(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load environmental data.",
      );
    } finally {
      setLoading(false);
    }
  }, [activeLocation]);

  // Clear stale city data immediately when location switches.
  useEffect(() => {
    setAnalytics(null);
    setSelectedStationId(null);
    setError(null);
  }, [activeLocation?.id]);

  return {
    status,
    analytics,
    loading,
    error,
    layerToggles,
    selectedStationId,
    setLayerToggle,
    setSelectedStationId,
    refresh,
  };
}
