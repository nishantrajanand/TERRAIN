import { useCallback, useEffect, useState } from "react";
import {
  configureEarthquakeScenario,
  fetchEarthquakeBuildings,
  fetchEarthquakeDiagnostics,
  fetchEarthquakeInfrastructure,
  fetchEarthquakeProvenance,
  fetchEarthquakeShaking,
  fetchEarthquakeState,
  prepareEarthquakeGrid,
  resetEarthquakeScreening,
  runEarthquakeScreening,
  stepEarthquakeScreening,
  type EqPreparePayload,
} from "@/services/earthquakeService";
import type {
  EarthquakeBuildingsResponse,
  EarthquakeDiagnosticsResponse,
  EarthquakeInfrastructureResponse,
  EarthquakeLayerToggles,
  EarthquakeProvenanceResponse,
  EarthquakeScenarioConfig,
  EarthquakeShakingResponse,
  EarthquakeStateResponse,
} from "@/types/earthquake";

export interface UseEarthquakeScreeningResult {
  state: EarthquakeStateResponse | null;
  shaking: EarthquakeShakingResponse | null;
  buildings: EarthquakeBuildingsResponse | null;
  infrastructure: EarthquakeInfrastructureResponse | null;
  diagnostics: EarthquakeDiagnosticsResponse | null;
  provenance: EarthquakeProvenanceResponse | null;
  loading: boolean;
  error: string | null;
  /** Result of the last successful action. */
  notice?: string | null;
  toggles: EarthquakeLayerToggles;
  setToggle: (key: keyof EarthquakeLayerToggles, value: boolean) => void;
  configure: (cfg: Partial<EarthquakeScenarioConfig>) => Promise<void>;
  prepare: (payload: EqPreparePayload) => Promise<void>;
  run: (maxSteps?: number) => Promise<void>;
  step: () => Promise<void>;
  reset: () => Promise<void>;
}

const DEFAULT_TOGGLES: EarthquakeLayerToggles = {
  epicentre: true,
  rings: true,
  heatmap: true,
  buildings: true,
  infrastructure: true,
  sweepWave: true,
};

export function useEarthquakeScreening(
  scenarioId: string | null,
  isEq: boolean,
): UseEarthquakeScreeningResult {
  const [state, setState] = useState<EarthquakeStateResponse | null>(null);
  const [shaking, setShaking] = useState<EarthquakeShakingResponse | null>(null);
  const [buildings, setBuildings] = useState<EarthquakeBuildingsResponse | null>(null);
  const [infrastructure, setInfrastructure] = useState<EarthquakeInfrastructureResponse | null>(null);
  const [diagnostics, setDiagnostics] = useState<EarthquakeDiagnosticsResponse | null>(null);
  const [provenance, setProvenance] = useState<EarthquakeProvenanceResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [toggles, setToggles] = useState<EarthquakeLayerToggles>(DEFAULT_TOGGLES);

  const setToggle = useCallback((key: keyof EarthquakeLayerToggles, value: boolean) => {
    setToggles((prev) => ({ ...prev, [key]: value }));
  }, []);

  const clearLocal = useCallback(() => {
    setState(null);
    setShaking(null);
    setBuildings(null);
    setInfrastructure(null);
    setDiagnostics(null);
    setProvenance(null);
    setError(null);
  }, []);

  const syncAll = useCallback(async (id: string) => {
    const [st, sh, bl, inf, dg, pr] = await Promise.all([
      fetchEarthquakeState(id),
      fetchEarthquakeShaking(id),
      fetchEarthquakeBuildings(id),
      fetchEarthquakeInfrastructure(id),
      fetchEarthquakeDiagnostics(id),
      fetchEarthquakeProvenance(id),
    ]);
    setState(st);
    setShaking(sh);
    setBuildings(bl);
    setInfrastructure(inf);
    setDiagnostics(dg);
    setProvenance(pr);
  }, []);

  useEffect(() => setNotice(null), [scenarioId]);

  useEffect(() => {
    if (!scenarioId || !isEq) {
      clearLocal();
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const [st, sh, bl, inf, dg, pr] = await Promise.all([
          fetchEarthquakeState(scenarioId),
          fetchEarthquakeShaking(scenarioId),
          fetchEarthquakeBuildings(scenarioId),
          fetchEarthquakeInfrastructure(scenarioId),
          fetchEarthquakeDiagnostics(scenarioId),
          fetchEarthquakeProvenance(scenarioId),
        ]);
        if (cancelled) return;
        setState(st);
        setShaking(sh);
        setBuildings(bl);
        setInfrastructure(inf);
        setDiagnostics(dg);
        setProvenance(pr);
      } catch {
        // Non-fatal on initial mount.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [scenarioId, isEq, clearLocal]);

  const configure = useCallback(
    async (cfg: Partial<EarthquakeScenarioConfig>) => {
      if (!scenarioId) return;
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        await configureEarthquakeScenario(scenarioId, cfg);
        await syncAll(scenarioId);
        setNotice("Earthquake configuration applied.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to configure earthquake scenario.");
      } finally {
        setLoading(false);
      }
    },
    [scenarioId, syncAll],
  );

  const prepare = useCallback(
    async (payload: EqPreparePayload) => {
      if (!scenarioId) return;
      setLoading(true);
      setError(null);
      try {
        await prepareEarthquakeGrid(scenarioId, payload);
        await syncAll(scenarioId);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to prepare earthquake grid.");
      } finally {
        setLoading(false);
      }
    },
    [scenarioId, syncAll],
  );

  const run = useCallback(
    async (maxSteps = 20) => {
      if (!scenarioId) return;
      setLoading(true);
      setError(null);
      setNotice(null);
      try {
        await runEarthquakeScreening(scenarioId, maxSteps);
        await syncAll(scenarioId);
        setNotice("Earthquake screening run finished.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Earthquake screening run failed.");
      } finally {
        setLoading(false);
      }
    },
    [scenarioId, syncAll],
  );

  const step = useCallback(async () => {
    if (!scenarioId) return;
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      await stepEarthquakeScreening(scenarioId);
      await syncAll(scenarioId);
      setNotice("Earthquake screening advanced one step.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Earthquake screening step failed.");
    } finally {
      setLoading(false);
    }
  }, [scenarioId, syncAll]);

  const reset = useCallback(async () => {
    if (!scenarioId) return;
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      await resetEarthquakeScreening(scenarioId);
      await syncAll(scenarioId);
      setNotice("Earthquake screening reset.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reset earthquake scenario.");
    } finally {
      setLoading(false);
    }
  }, [scenarioId, syncAll]);

  return {
    state,
    shaking,
    buildings,
    infrastructure,
    diagnostics,
    provenance,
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
  };
}
