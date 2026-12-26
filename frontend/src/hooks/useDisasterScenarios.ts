import { useCallback, useEffect, useRef, useState } from "react";
import {
  createDisasterScenario,
  deleteDisasterScenario,
  fetchDisasterEvents,
  fetchDisasterScenarios,
  fetchDisasterScenarioTypes,
  fetchDisasterStatus,
  runDisasterLifecycleAction,
  validateDisasterScenario,
} from "@/services/disasterService";
import type {
  DisasterEvent,
  DisasterScenarioRecord,
  DisasterScenarioTypeMeta,
  DisasterStatusResponse,
  DisasterType,
  DisasterValidationResult,
} from "@/types/disaster";
import type { LocationResult } from "@/types/geography";

export interface UseDisasterScenariosResult {
  status: DisasterStatusResponse | null;
  scenarioTypes: DisasterScenarioTypeMeta[];
  scenarios: DisasterScenarioRecord[];
  activeScenario: DisasterScenarioRecord | null;
  events: DisasterEvent[];
  validation: DisasterValidationResult | null;
  loading: boolean;
  error: string | null;
  boundaryVisible: boolean;
  setBoundaryVisible: (val: boolean) => void;
  selectScenario: (scenarioId: string | null) => Promise<void>;
  refresh: () => Promise<void>;
  createDefaultScenario: (scenarioType: DisasterType, customName?: string, seed?: number) => Promise<void>;
  validateActive: () => Promise<void>;
  runAction: (action: "start" | "pause" | "resume" | "step" | "reset" | "stop") => Promise<void>;
  deleteActive: () => Promise<void>;
}

function makeDefaultBBox(lat: number, lon: number) {
  const half = 0.015; // ~3.3 km x ~3.1 km (~10 km² well within 100 km² limit)
  return {
    south: Number((lat - half).toFixed(4)),
    west: Number((lon - half).toFixed(4)),
    north: Number((lat + half).toFixed(4)),
    east: Number((lon + half).toFixed(4)),
  };
}

export function useDisasterScenarios(
  activeLocation: LocationResult | null,
): UseDisasterScenariosResult {
  const [status, setStatus] = useState<DisasterStatusResponse | null>(null);
  const [scenarioTypes, setScenarioTypes] = useState<DisasterScenarioTypeMeta[]>([]);
  const [scenarios, setScenarios] = useState<DisasterScenarioRecord[]>([]);
  const [activeScenarioId, setActiveScenarioId] = useState<string | null>(null);
  const [events, setEvents] = useState<DisasterEvent[]>([]);
  const [validation, setValidation] = useState<DisasterValidationResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [boundaryVisible, setBoundaryVisible] = useState(true);

  const activeScenarioIdRef = useRef<string | null>(null);
  activeScenarioIdRef.current = activeScenarioId;
  const activeLocRef = useRef<LocationResult | null>(activeLocation);
  activeLocRef.current = activeLocation;

  const loadMeta = useCallback(async () => {
    try {
      const [st, types] = await Promise.all([
        fetchDisasterStatus(),
        fetchDisasterScenarioTypes(),
      ]);
      setStatus(st);
      setScenarioTypes(types);
    } catch {
      // Backend offline — non-fatal.
    }
  }, []);

  const refresh = useCallback(async () => {
    const loc = activeLocRef.current;
    setLoading(true);
    setError(null);
    try {
      await loadMeta();
      const list = await fetchDisasterScenarios(loc?.name ?? null);
      setScenarios(list);
      const curId = activeScenarioIdRef.current;
      const stillValid = curId ? list.find((s) => s.scenario_id === curId) : undefined;
      if (stillValid) {
        const ev = await fetchDisasterEvents(stillValid.scenario_id);
        setEvents(ev);
      } else if (list.length > 0) {
        setActiveScenarioId(list[0].scenario_id);
        const ev = await fetchDisasterEvents(list[0].scenario_id);
        setEvents(ev);
      } else {
        setActiveScenarioId(null);
        setEvents([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load disaster scenarios.");
    } finally {
      setLoading(false);
    }
  }, [loadMeta]);

  useEffect(() => {
    void loadMeta();
  }, [loadMeta]);

  // Cancel/stop any running scenario for the previous city & clear stale UI state on city switch.
  useEffect(() => {
    const prevId = activeScenarioIdRef.current;
    if (prevId) {
      void runDisasterLifecycleAction(prevId, "stop").catch(() => {
        // Non-fatal if already stopped or backend offline.
      });
    }
    setActiveScenarioId(null);
    setScenarios([]);
    setEvents([]);
    setValidation(null);
    setError(null);
  }, [activeLocation?.id]);

  const selectScenario = useCallback(async (scenarioId: string | null) => {
    setActiveScenarioId(scenarioId);
    setValidation(null);
    if (!scenarioId) {
      setEvents([]);
      return;
    }
    try {
      const ev = await fetchDisasterEvents(scenarioId);
      setEvents(ev);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load scenario events.");
    }
  }, []);

  const createDefaultScenario = useCallback(
    async (scenarioType: DisasterType, customName?: string, seed = 42) => {
      const loc = activeLocRef.current;
      if (!loc) {
        setError("Select a location before creating a disaster scenario.");
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const created = await createDisasterScenario({
          scenario_type: scenarioType,
          name: customName?.trim() || `${loc.name} ${scenarioType} Scenario`,
          location_name: loc.name,
          location_id: loc.id,
          bbox: makeDefaultBBox(loc.lat, loc.lon),
          config: {
            time_step_s: 10,
            max_duration_s: 3600,
            random_seed: seed,
            max_objects: 500,
            target_update_hz: 1,
            parameters: {},
          },
        });
        setScenarios((prev) => [created, ...prev]);
        setActiveScenarioId(created.scenario_id);
        setValidation(null);
        const ev = await fetchDisasterEvents(created.scenario_id);
        setEvents(ev);
        await loadMeta();
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to create scenario.");
      } finally {
        setLoading(false);
      }
    },
    [loadMeta],
  );

  const validateActive = useCallback(async () => {
    const id = activeScenarioIdRef.current;
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const res = await validateDisasterScenario(id);
      setValidation(res);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Validation failed.");
    } finally {
      setLoading(false);
    }
  }, [refresh]);

  const runAction = useCallback(
    async (action: "start" | "pause" | "resume" | "step" | "reset" | "stop") => {
      const id = activeScenarioIdRef.current;
      if (!id) return;
      setLoading(true);
      setError(null);
      try {
        const updated = await runDisasterLifecycleAction(id, action);
        setScenarios((prev) =>
          prev.map((s) => (s.scenario_id === updated.scenario_id ? updated : s)),
        );
        const ev = await fetchDisasterEvents(updated.scenario_id);
        setEvents(ev);
        await loadMeta();
      } catch (err) {
        setError(err instanceof Error ? err.message : `Lifecycle action '${action}' failed.`);
      } finally {
        setLoading(false);
      }
    },
    [loadMeta],
  );

  const deleteActive = useCallback(async () => {
    const id = activeScenarioIdRef.current;
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      await deleteDisasterScenario(id);
      setScenarios((prev) => prev.filter((s) => s.scenario_id !== id));
      setActiveScenarioId(null);
      setEvents([]);
      setValidation(null);
      await loadMeta();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete scenario.");
    } finally {
      setLoading(false);
    }
  }, [loadMeta]);

  const activeScenario =
    scenarios.find((s) => s.scenario_id === activeScenarioId) ?? null;

  return {
    status,
    scenarioTypes,
    scenarios,
    activeScenario,
    events,
    validation,
    loading,
    error,
    boundaryVisible,
    setBoundaryVisible,
    selectScenario,
    refresh,
    createDefaultScenario,
    validateActive,
    runAction,
    deleteActive,
  };
}
