import { useCallback, useEffect, useState } from "react";
import {
  configureFireScenario,
  evaluateFireExposure,
  fetchFireDiagnostics,
  fetchFireHeat,
  fetchFireSpread,
  fetchFireState,
  prepareFireGrid,
  resetFireScreening,
  runFireScreening,
  stepFireScreening,
  type FirePointInputPayload,
  type FirePreparePayload,
} from "@/services/fireService";
import type {
  FireDiagnosticsResponse,
  FireExposureSummary,
  FireHeatResponse,
  FireLayerToggles,
  FireScenarioConfig,
  FireSpreadResponse,
  FireStateResponse,
} from "@/types/fire";

export interface UseFireScreeningResult {
  state: FireStateResponse | null;
  diagnostics: FireDiagnosticsResponse | null;
  spread: FireSpreadResponse | null;
  heat: FireHeatResponse | null;
  exposure: FireExposureSummary | null;
  loading: boolean;
  error: string | null;
  /** Result of the last successful action. */
  notice?: string | null;
  toggles: FireLayerToggles;
  setToggle: (key: keyof FireLayerToggles, value: boolean) => void;
  configure: (cfg: Partial<FireScenarioConfig>) => Promise<void>;
  prepare: (payload: FirePreparePayload) => Promise<void>;
  run: (maxSteps?: number) => Promise<void>;
  step: () => Promise<void>;
  reset: () => Promise<void>;
  computeExposure: (buildings: FirePointInputPayload[], roads: FirePointInputPayload[]) => Promise<void>;
  clearLocal: () => void;
}

const DEFAULT_TOGGLES: FireLayerToggles = {
  activeFire: true,
  burnedArea: true,
  fuelEligibility: false,
  heatExposure: true,
  buildingExposure: true,
  roadExposure: true,
  windDirection: true,
};

export function useFireScreening(scenarioId: string | null, isFire: boolean): UseFireScreeningResult {
  const [state, setState] = useState<FireStateResponse | null>(null);
  const [diagnostics, setDiagnostics] = useState<FireDiagnosticsResponse | null>(null);
  const [spread, setSpread] = useState<FireSpreadResponse | null>(null);
  const [heat, setHeat] = useState<FireHeatResponse | null>(null);
  const [exposure, setExposure] = useState<FireExposureSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [toggles, setToggles] = useState<FireLayerToggles>(DEFAULT_TOGGLES);

  const setToggle = useCallback((key: keyof FireLayerToggles, value: boolean) => {
    setToggles((prev) => ({ ...prev, [key]: value }));
  }, []);

  const clearLocal = useCallback(() => {
    setState(null);
    setDiagnostics(null);
    setSpread(null);
    setHeat(null);
    setExposure(null);
    setError(null);
  }, []);

  useEffect(() => setNotice(null), [scenarioId]);

  // Automatically clear stale fire state when switching scenarios or cities.
  useEffect(() => {
    if (!scenarioId || !isFire) {
      clearLocal();
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const [st, diag, sp, ht] = await Promise.all([
          fetchFireState(scenarioId),
          fetchFireDiagnostics(scenarioId),
          fetchFireSpread(scenarioId),
          fetchFireHeat(scenarioId),
        ]);
        if (cancelled) return;
        setState(st);
        setDiagnostics(diag);
        setSpread(sp);
        setHeat(ht);
      } catch {
        // Non-fatal on initial mount.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [scenarioId, isFire, clearLocal]);

  const syncOutputs = useCallback(async (id: string) => {
    const [st, diag, sp, ht] = await Promise.all([
      fetchFireState(id),
      fetchFireDiagnostics(id),
      fetchFireSpread(id),
      fetchFireHeat(id),
    ]);
    setState(st);
    setDiagnostics(diag);
    setSpread(sp);
    setHeat(ht);
  }, []);

  const configure = useCallback(
    async (cfg: Partial<FireScenarioConfig>) => {
      if (!scenarioId) return;
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        const diag = await configureFireScenario(scenarioId, cfg);
        setDiagnostics(diag);
        setExposure(null);
        await syncOutputs(scenarioId);
        setNotice("Fire configuration applied.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to configure fire scenario.");
      } finally {
        setLoading(false);
      }
    },
    [scenarioId, syncOutputs],
  );

  const prepare = useCallback(
    async (payload: FirePreparePayload) => {
      if (!scenarioId) return;
      setLoading(true);
      setError(null);
      try {
        const diag = await prepareFireGrid(scenarioId, payload);
        setDiagnostics(diag);
        setExposure(null);
        await syncOutputs(scenarioId);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to prepare fire fuel grid.");
      } finally {
        setLoading(false);
      }
    },
    [scenarioId, syncOutputs],
  );

  const run = useCallback(
    async (maxSteps = 20) => {
      if (!scenarioId) return;
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        await runFireScreening(scenarioId, maxSteps);
        await syncOutputs(scenarioId);
        setNotice("Fire screening run finished.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Fire screening run failed.");
      } finally {
        setLoading(false);
      }
    },
    [scenarioId, syncOutputs],
  );

  const step = useCallback(async () => {
    if (!scenarioId) return;
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      await stepFireScreening(scenarioId);
      await syncOutputs(scenarioId);
      setNotice("Fire screening advanced one step.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Fire screening step failed.");
    } finally {
      setLoading(false);
    }
  }, [scenarioId, syncOutputs]);

  const reset = useCallback(async () => {
    if (!scenarioId) return;
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      await resetFireScreening(scenarioId);
      setExposure(null);
      await syncOutputs(scenarioId);
      setNotice("Fire screening reset.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset fire scenario.");
    } finally {
      setLoading(false);
    }
  }, [scenarioId, syncOutputs]);

  const computeExposure = useCallback(
    async (buildings: FirePointInputPayload[], roads: FirePointInputPayload[]) => {
      if (!scenarioId) return;
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        const res = await evaluateFireExposure(scenarioId, { buildings, roads });
        setExposure(res);
        setNotice("Exposure screening finished.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to screen fire exposure.");
      } finally {
        setLoading(false);
      }
    },
    [scenarioId],
  );

  return {
    state,
    diagnostics,
    spread,
    heat,
    exposure,
    loading,
    error,
    notice,
    toggles,
    setToggle,
    configure,
    prepare,
    run,
    step,
    reset,
    computeExposure,
    clearLocal,
  };
}
