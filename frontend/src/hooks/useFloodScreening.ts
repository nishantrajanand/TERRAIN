import { useCallback, useEffect, useRef, useState } from "react";
import {
  configureFloodScenario,
  evaluateFloodExposure,
  fetchFloodDiagnostics,
  fetchFloodExtent,
  fetchFloodFlow,
  fetchFloodState,
  prepareFloodTerrain,
  resetFloodScreening,
  runFloodScreening,
  stepFloodScreening,
  type ExposureFeaturePayload,
} from "@/services/floodService";
import type {
  FloodDiagnosticsResponse,
  FloodExposureSummary,
  FloodExtentResponse,
  FloodFlowResponse,
  FloodLayerToggles,
  FloodScenarioConfig,
  FloodStateResponse,
} from "@/types/flood";

export interface UseFloodScreeningResult {
  state: FloodStateResponse | null;
  diagnostics: FloodDiagnosticsResponse | null;
  extent: FloodExtentResponse | null;
  flow: FloodFlowResponse | null;
  exposure: FloodExposureSummary | null;
  loading: boolean;
  error: string | null;
  /** Result of the last successful action. */
  notice?: string | null;
  /** What the map layer did with the latest extent. */
  renderStatus?: string | null;
  setRenderStatus?: (status: string | null) => void;
  scenarioId?: string | null;
  /** Configuration last applied to this scenario in this browser session. */
  appliedConfig?: Partial<FloodScenarioConfig> | null;
  toggles: FloodLayerToggles;
  setToggle: (key: keyof FloodLayerToggles, value: boolean) => void;
  configure: (cfg: Partial<FloodScenarioConfig>) => Promise<void>;
  prepareTerrain: () => Promise<void>;
  run: (maxSteps?: number) => Promise<void>;
  step: () => Promise<void>;
  reset: () => Promise<void>;
  computeExposure: (buildings: ExposureFeaturePayload[], roads: ExposureFeaturePayload[]) => Promise<void>;
}

export function useFloodScreening(scenarioId: string | null, isFlood: boolean): UseFloodScreeningResult {
  const [state, setState] = useState<FloodStateResponse | null>(null);
  const [diagnostics, setDiagnostics] = useState<FloodDiagnosticsResponse | null>(null);
  const [extent, setExtent] = useState<FloodExtentResponse | null>(null);
  const [flow, setFlow] = useState<FloodFlowResponse | null>(null);
  const [exposure, setExposure] = useState<FloodExposureSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [toggles, setToggles] = useState<FloodLayerToggles>({
    extent: true,
    depthColors: true,
    flowDirections: false,
    buildingExposure: true,
    roadExposure: true,
  });

  const [renderStatus, setRenderStatus] = useState<string | null>(null);
  // Every action takes a number; a later action, scenario switch or unmount makes it stale.
  const generation = useRef(0);
  const begin = useCallback(() => {
    const mine = ++generation.current;
    return () => mine === generation.current;
  }, []);
  useEffect(() => {
    setLoading(false);
    return () => { generation.current += 1; };
  }, [scenarioId, isFlood]);

  const appliedConfigs = useRef(new Map<string, Partial<FloodScenarioConfig>>());

  const setToggle = useCallback((key: keyof FloodLayerToggles, value: boolean) => {
    setToggles((prev) => ({ ...prev, [key]: value }));
  }, []);

  useEffect(() => setNotice(null), [scenarioId]);

  // Reset flood data cleanly when switching away from a flood scenario.
  useEffect(() => {
    if (!scenarioId || !isFlood) {
      setState(null);
      setDiagnostics(null);
      setExtent(null);
      setFlow(null);
      setExposure(null);
      setError(null);
      return;
    }
    // Never show one scenario's results while another one loads.
    setState(null);
    setDiagnostics(null);
    setExtent(null);
    setFlow(null);
    setExposure(null);
    setError(null);
    let cancelled = false;
    void (async () => {
      try {
        const [st, diag] = await Promise.all([
          fetchFloodState(scenarioId),
          fetchFloodDiagnostics(scenarioId),
        ]);
        if (cancelled) return;
        setState(st);
        setDiagnostics(diag);
      } catch {
        // Non-fatal on initial mount.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [scenarioId, isFlood]);

  const syncOutputs = useCallback(async (id: string, current: () => boolean) => {
    const [st, diag, ext, fl] = await Promise.all([
      fetchFloodState(id),
      fetchFloodDiagnostics(id),
      fetchFloodExtent(id),
      fetchFloodFlow(id),
    ]);
    if (current()) {
      setState(st);
      setDiagnostics(diag);
      setExtent(ext);
      setFlow(fl);
    }
    return ext;
  }, []);

  const configure = useCallback(
    async (cfg: Partial<FloodScenarioConfig>) => {
      if (!scenarioId || !isFlood) return;
      const current = begin();
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        const diag = await configureFloodScenario(scenarioId, cfg);
        appliedConfigs.current.set(scenarioId, cfg);
        if (!current()) return;
        setDiagnostics(diag);
        // The backend zeroes depths on configure, so drawn outputs are out of date.
        setExtent(null);
        setFlow(null);
        setExposure(null);
        const st = await fetchFloodState(scenarioId);
        if (!current()) return;
        setState(st);
        setNotice("Flood configuration applied.");
      } catch (err) {
        if (current()) setError(err instanceof Error ? err.message : "Failed to configure flood scenario.");
      } finally {
        if (current()) setLoading(false);
      }
    },
    [scenarioId, isFlood],
  );

  const prepareTerrain = useCallback(async () => {
    if (!scenarioId || !isFlood) return;
    const current = begin();
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      const diag = await prepareFloodTerrain(scenarioId);
      if (!current()) return;
      setDiagnostics(diag);
      await syncOutputs(scenarioId, current);
      if (current()) setNotice("Terrain prepared. Click Run next.");
    } catch (err) {
      if (current()) setError(err instanceof Error ? err.message : "Failed to prepare DEM terrain.");
    } finally {
      if (current()) setLoading(false);
    }
  }, [scenarioId, isFlood, syncOutputs]);

  const run = useCallback(
    async (maxSteps = 20) => {
      if (!scenarioId || !isFlood) return;
      const current = begin();
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        await runFloodScreening(scenarioId, maxSteps);
        const ext = await syncOutputs(scenarioId, current);
        if (!current()) return;
        setNotice(
          !ext || ext.total_inundated_cells === 0
            ? "Calculation finished: no inundated cells."
            : `Calculation finished: ${ext.total_inundated_cells} inundated cells in ${ext.returned_cells} map shapes` +
              `${ext.simplified ? " (simplified)" : ""}, max depth ${ext.max_depth_m ?? "unavailable"} m.`,
        );
      } catch (err) {
        if (current()) setError(err instanceof Error ? err.message : "Flood screening run failed.");
      } finally {
        if (current()) setLoading(false);
      }
    },
    [scenarioId, isFlood, syncOutputs],
  );

  const step = useCallback(async () => {
    if (!scenarioId || !isFlood) return;
    const current = begin();
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      await stepFloodScreening(scenarioId);
      await syncOutputs(scenarioId, current);
      if (current()) setNotice("Flood screening advanced one step.");
    } catch (err) {
      if (current()) setError(err instanceof Error ? err.message : "Flood step failed.");
    } finally {
      if (current()) setLoading(false);
    }
  }, [scenarioId, isFlood, syncOutputs]);

  const reset = useCallback(async () => {
    if (!scenarioId || !isFlood) return;
    const current = begin();
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      await resetFloodScreening(scenarioId);
      await syncOutputs(scenarioId, current);
      if (!current()) return;
      setExposure(null);
      setNotice("Flood screening reset.");
    } catch (err) {
      if (current()) setError(err instanceof Error ? err.message : "Flood reset failed.");
    } finally {
      if (current()) setLoading(false);
    }
  }, [scenarioId, isFlood, syncOutputs]);

  const computeExposure = useCallback(
    async (buildings: ExposureFeaturePayload[], roads: ExposureFeaturePayload[]) => {
      if (!scenarioId || !isFlood) return;
      const current = begin();
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        const summary = await evaluateFloodExposure(scenarioId, { buildings, roads });
        if (!current()) return;
        setExposure(summary);
        setNotice("Exposure screening finished.");
      } catch (err) {
        if (current()) setError(err instanceof Error ? err.message : "Exposure evaluation failed.");
      } finally {
        if (current()) setLoading(false);
      }
    },
    [scenarioId, isFlood],
  );

  return {
    state,
    diagnostics,
    extent,
    flow,
    exposure,
    loading,
    error,
    notice,
    renderStatus,
    setRenderStatus,
    scenarioId,
    appliedConfig: scenarioId ? (appliedConfigs.current.get(scenarioId) ?? null) : null,
    toggles,
    setToggle,
    configure,
    prepareTerrain,
    run,
    step,
    reset,
    computeExposure,
  };
}
