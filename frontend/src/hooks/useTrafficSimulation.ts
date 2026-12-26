import { useCallback, useEffect, useRef, useState } from "react";
import {
  buildTrafficNetwork,
  fetchTrafficAnalytics,
  fetchTrafficSimulationState,
  fetchTrafficStatus,
  pauseTrafficSimulation,
  resetTrafficSimulation,
  resumeTrafficSimulation,
  startTrafficSimulation,
  stepTrafficSimulation,
  stopTrafficSimulation,
} from "@/services/trafficService";
import type { AreaDataResponse } from "@/types/geography";
import type {
  DemandLevel,
  PlaybackSpeed,
  SimulationStateResponse,
  TrafficAnalyticsResponse,
  TrafficNetworkSummary,
  TrafficStatusResponse,
} from "@/types/traffic";

export interface UseTrafficSimulationResult {
  status: TrafficStatusResponse | null;
  networkSummary: TrafficNetworkSummary | null;
  simState: SimulationStateResponse | null;
  analytics: TrafficAnalyticsResponse | null;
  loading: boolean;
  error: string | null;
  playbackSpeed: PlaybackSpeed;
  demandLevel: DemandLevel;
  customCount: number;
  seed: number;
  durationS: number;
  trafficVisible: boolean;
  congestionVisible: boolean;
  signalsVisible: boolean;
  selectedVehicleId: string | null;
  selectedEdgeId: string | null;
  selectedIntersectionId: string | null;
  setPlaybackSpeed: (speed: PlaybackSpeed) => void;
  setDemandLevel: (level: DemandLevel) => void;
  setCustomCount: (count: number) => void;
  setSeed: (seed: number) => void;
  setDurationS: (s: number) => void;
  setTrafficVisible: (v: boolean) => void;
  setCongestionVisible: (v: boolean) => void;
  setSignalsVisible: (v: boolean) => void;
  setSelectedVehicleId: (id: string | null) => void;
  setSelectedEdgeId: (id: string | null) => void;
  setSelectedIntersectionId: (id: string | null) => void;
  refreshStatus: () => Promise<void>;
  buildNetwork: (areaData: AreaDataResponse | null, locationName?: string | null) => Promise<void>;
  start: () => Promise<void>;
  pause: () => Promise<void>;
  resume: () => Promise<void>;
  stop: () => Promise<void>;
  stepOnce: (steps?: number) => Promise<void>;
  reset: () => Promise<void>;
  refreshAnalytics: () => Promise<void>;
}

export function useTrafficSimulation(): UseTrafficSimulationResult {
  const [status, setStatus] = useState<TrafficStatusResponse | null>(null);
  const [networkSummary, setNetworkSummary] = useState<TrafficNetworkSummary | null>(null);
  const [simState, setSimState] = useState<SimulationStateResponse | null>(null);
  const [analytics, setAnalytics] = useState<TrafficAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [playbackSpeed, setPlaybackSpeed] = useState<PlaybackSpeed>(1);
  const [demandLevel, setDemandLevel] = useState<DemandLevel>("medium");
  const [customCount, setCustomCount] = useState(60);
  const [seed, setSeed] = useState(42);
  const [durationS, setDurationS] = useState(600);

  const [trafficVisible, setTrafficVisible] = useState(true);
  const [congestionVisible, setCongestionVisible] = useState(true);
  const [signalsVisible, setSignalsVisible] = useState(true);
  const [selectedVehicleId, setSelectedVehicleId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [selectedIntersectionId, setSelectedIntersectionId] = useState<string | null>(null);

  const steppingRef = useRef(false);
  const analyticsTickRef = useRef(0);

  const refreshStatus = useCallback(async () => {
    try {
      const res = await fetchTrafficStatus();
      setStatus(res);
      if (res.network_summary) setNetworkSummary(res.network_summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to check traffic engine status.");
    }
  }, []);

  const refreshAnalytics = useCallback(async () => {
    try {
      const res = await fetchTrafficAnalytics();
      setAnalytics(res);
    } catch {
      // Non-fatal during polling.
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);

  const buildNetwork = useCallback(
    async (areaData: AreaDataResponse | null, locationName?: string | null) => {
      if (!areaData || areaData.roads.length === 0) {
        setError("Load city roads on the map first before building the traffic network.");
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const summary = await buildTrafficNetwork(areaData, locationName);
        setNetworkSummary(summary);
        setSimState(null);
        setAnalytics(null);
        setSelectedVehicleId(null);
        setSelectedEdgeId(null);
        setSelectedIntersectionId(null);
        await refreshStatus();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to build road network.");
      } finally {
        setLoading(false);
      }
    },
    [refreshStatus],
  );

  const start = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const next = await startTrafficSimulation({
        demand_level: demandLevel,
        custom_vehicle_count: demandLevel === "custom" ? customCount : undefined,
        max_active_vehicles: 160,
        duration_s: durationS,
        step_size_s: 0.5,
        seed,
      });
      setSimState(next);
      setSelectedVehicleId(null);
      await refreshAnalytics();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start simulation.");
    } finally {
      setLoading(false);
    }
  }, [demandLevel, customCount, durationS, seed, refreshAnalytics]);

  const pause = useCallback(async () => {
    try {
      const next = await pauseTrafficSimulation();
      setSimState(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to pause simulation.");
    }
  }, []);

  const resume = useCallback(async () => {
    try {
      const next = await resumeTrafficSimulation();
      setSimState(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resume simulation.");
    }
  }, []);

  const stop = useCallback(async () => {
    try {
      const next = await stopTrafficSimulation();
      setSimState(next);
      await refreshAnalytics();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to stop simulation.");
    }
  }, [refreshAnalytics]);

  const stepOnce = useCallback(
    async (steps = 1) => {
      try {
        const next = await stepTrafficSimulation(steps);
        setSimState(next);
        await refreshAnalytics();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to step simulation.");
      }
    },
    [refreshAnalytics],
  );

  const reset = useCallback(async () => {
    try {
      const next = await resetTrafficSimulation();
      setSimState(next);
      setSelectedVehicleId(null);
      setSelectedEdgeId(null);
      setSelectedIntersectionId(null);
      await refreshAnalytics();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset simulation.");
    }
  }, [refreshAnalytics]);

  // Fixed-cadence driver loop (500ms wall-clock) scaled smoothly by playbackSpeed.
  useEffect(() => {
    if (simState?.status !== "running") return;
    const intervalMs = playbackSpeed === 0.5 ? 1000 : 500;
    const stepsPerTick = playbackSpeed <= 1 ? 1 : Math.min(10, Math.round(playbackSpeed));

    const timer = window.setInterval(async () => {
      if (steppingRef.current) return;
      steppingRef.current = true;
      try {
        const next = await stepTrafficSimulation(stepsPerTick);
        setSimState(next);
        analyticsTickRef.current += 1;
        if (analyticsTickRef.current % 3 === 0 || next.status === "completed") {
          void refreshAnalytics();
        }
      } catch {
        // Keep last state; avoid spamming error banners on transient tick drop.
      } finally {
        steppingRef.current = false;
      }
    }, intervalMs);

    return () => {
      window.clearInterval(timer);
    };
  }, [simState?.status, playbackSpeed, refreshAnalytics]);

  // Fetch route geometry once when user selects a specific vehicle for route highlight.
  useEffect(() => {
    if (!selectedVehicleId || !simState) return;
    const existing = simState.vehicles.find((v) => v.id === selectedVehicleId);
    if (existing?.route_geometry) return;
    let cancelled = false;
    void fetchTrafficSimulationState(true)
      .then((full) => {
        if (!cancelled) setSimState(full);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedVehicleId]); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    status,
    networkSummary,
    simState,
    analytics,
    loading,
    error,
    playbackSpeed,
    demandLevel,
    customCount,
    seed,
    durationS,
    trafficVisible,
    congestionVisible,
    signalsVisible,
    selectedVehicleId,
    selectedEdgeId,
    selectedIntersectionId,
    setPlaybackSpeed,
    setDemandLevel,
    setCustomCount,
    setSeed,
    setDurationS,
    setTrafficVisible,
    setCongestionVisible,
    setSignalsVisible,
    setSelectedVehicleId,
    setSelectedEdgeId,
    setSelectedIntersectionId,
    refreshStatus,
    buildNetwork,
    start,
    pause,
    resume,
    stop,
    stepOnce,
    reset,
    refreshAnalytics,
  };
}
