import { useState } from "react";
import {
  CheckCircle2,
  Pause,
  Play,
  Plus,
  RotateCcw,
  ShieldAlert,
  Square,
  StepForward,
  Trash2,
  X,
} from "lucide-react";
import { EvacuationWorkspace } from "@/components/disaster/EvacuationWorkspace";
import { EarthquakeWorkspace } from "@/components/disaster/EarthquakeWorkspace";
import { FireWorkspace } from "@/components/disaster/FireWorkspace";
import { FloodWorkspace } from "@/components/disaster/FloodWorkspace";
import type { UseDisasterScenariosResult } from "@/hooks/useDisasterScenarios";
import type { UseEarthquakeScreeningResult } from "@/hooks/useEarthquakeScreening";
import type { UseFireScreeningResult } from "@/hooks/useFireScreening";
import type { UseFloodScreeningResult } from "@/hooks/useFloodScreening";
import type { DisasterType } from "@/types/disaster";

type DisasterTab = "overview" | "events" | "inputs" | "limits";

interface DisasterPanelProps {
  disaster: UseDisasterScenariosResult;
  flood?: UseFloodScreeningResult;
  fire?: UseFireScreeningResult;
  earthquake?: UseEarthquakeScreeningResult;
  locationName?: string | null;
  onClose: () => void;
  onFocusCoords?: (lat: number, lon: number) => void;
  onComputeFloodExposure?: () => void;
  onPrepareFireGrid?: (fetchDem: boolean) => void;
  onComputeFireExposure?: () => void;
  onPrepareEarthquakeGrid?: () => void;
  onSelectBuildingId?: (buildingId: string) => void;
}

const DISASTER_TYPES: DisasterType[] = ["FLOOD", "FIRE", "EARTHQUAKE", "EVACUATION"];

/** Hazard workspaces have their own run controls, so the record-level row is secondary there. */
function LifecycleSection({ collapsed, children }: { collapsed: boolean; children: React.ReactNode }) {
  if (!collapsed) return <>{children}</>;
  return (
    <details style={{ marginBottom: 6 }}>
      <summary style={{ fontSize: 10.5, cursor: "pointer", color: "var(--text-muted)" }}>
        Scenario lifecycle (record controls)
      </summary>
      {children}
    </details>
  );
}

export function DisasterPanel({
  disaster,
  flood,
  fire,
  earthquake,
  locationName,
  onClose,
  onFocusCoords,
  onComputeFloodExposure,
  onPrepareFireGrid,
  onComputeFireExposure,
  onPrepareEarthquakeGrid,
  onSelectBuildingId,
}: DisasterPanelProps) {
  const [tab, setTab] = useState<DisasterTab>("overview");
  const [selectedType, setSelectedType] = useState<DisasterType>("FLOOD");
  const [customName, setCustomName] = useState("");
  const [seedInput, setSeedInput] = useState("42");

  const sc = disaster.activeScenario;
  const st = sc?.status ?? null;
  const canValidate = Boolean(sc && st !== "running");
  const canStart = Boolean(sc && st === "validated");
  const canPause = Boolean(sc && st === "running");
  const canResume = Boolean(sc && st === "paused");
  const canStep = Boolean(sc && (st === "validated" || st === "paused" || st === "running"));
  const canReset = Boolean(sc && st !== "running" && st !== "configured" && st !== "draft");
  const canStop = Boolean(sc && st !== "stopped");

  async function handleCreate() {
    const parsedSeed = Number.parseInt(seedInput, 10);
    const safeSeed = Number.isFinite(parsedSeed) && parsedSeed >= 0 ? parsedSeed : 42;
    await disaster.createDefaultScenario(selectedType, customName, safeSeed);
    setCustomName("");
  }

  return (
    <aside className="disaster-panel" aria-label="Disaster scenario foundation panel">
      <div className="layer-manager-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <ShieldAlert size={13} color="var(--accent)" />
          <span>Disaster Scenarios</span>
          <span className="disaster-badge framework">
            {sc?.scenario_type === "FLOOD"
              ? "D8 SCREENING"
              : sc?.scenario_type === "FIRE"
                ? "FIRE SCREENING"
                : sc?.scenario_type === "EARTHQUAKE"
                  ? "EQ SCREENING"
                  : sc?.scenario_type === "EVACUATION"
                    ? "FRAMEWORK ONLY"
                    : "SCREENING"}
          </span>
        </div>
        <button
          type="button"
          className="btn btn-ghost"
          style={{ height: 20, padding: "0 4px" }}
          onClick={onClose}
          aria-label="Close disaster panel"
        >
          <X size={13} />
        </button>
      </div>

      <div className="disaster-controls-box">
        <div className="disaster-type-row">
          <select
            aria-label="Disaster scenario type"
            value={selectedType}
            onChange={(e) => setSelectedType(e.target.value as DisasterType)}
            className="disaster-select"
          >
            {DISASTER_TYPES.map((dt) => (
              <option key={dt} value={dt}>
                {dt === "FLOOD"
                  ? "FLOOD (D8 Screening)"
                  : dt === "FIRE"
                    ? "FIRE (Heat Screening)"
                    : dt === "EARTHQUAKE"
                      ? "EARTHQUAKE (Screening)"
                      : `${dt} (Framework)`}
              </option>
            ))}
          </select>
          <input
            type="number"
            aria-label="Scenario random seed"
            value={seedInput}
            onChange={(e) => setSeedInput(e.target.value)}
            min={0}
            className="disaster-seed-input"
            title="Deterministic PRNG seed"
          />
        </div>
        <div style={{ display: "flex", gap: 4, marginTop: 4 }}>
          <input
            type="text"
            aria-label="Scenario name"
            placeholder={`${locationName ?? "City"} scenario name`}
            value={customName}
            onChange={(e) => setCustomName(e.target.value)}
            className="disaster-name-input"
          />
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 25, fontSize: 10.5, padding: "0 8px" }}
            disabled={disaster.loading || !locationName}
            onClick={() => void handleCreate()}
          >
            <Plus size={11} /> Create
          </button>
        </div>

        {disaster.scenarios.length > 0 && (
          <div style={{ display: "flex", alignItems: "center", gap: 4, marginTop: 5 }}>
            <select
              aria-label="Active scenario selector"
              value={sc?.scenario_id ?? ""}
              onChange={(e) => void disaster.selectScenario(e.target.value || null)}
              className="disaster-select"
              style={{ flex: 1 }}
            >
              {disaster.scenarios.map((item) => (
                <option key={item.scenario_id} value={item.scenario_id}>
                  [{item.scenario_type}] {item.name}
                </option>
              ))}
            </select>
            <label style={{ fontSize: 10, display: "flex", alignItems: "center", gap: 3, whiteSpace: "nowrap" }}>
              <input
                type="checkbox"
                checked={disaster.boundaryVisible}
                onChange={(e) => disaster.setBoundaryVisible(e.target.checked)}
              />
              Area
            </label>
          </div>
        )}

        {disaster.error && (
          <div className="traffic-error" role="alert" style={{ marginTop: 5 }}>
            {disaster.error}
          </div>
        )}
      </div>

      <div className="disaster-tabs">
        {(
          [
            ["overview", "Over"],
            ["events", "Events"],
            ["inputs", "Inputs"],
            ["limits", "Limits"],
          ] as [DisasterTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`env-tab ${tab === id ? "active" : ""}`}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="disaster-body">
        {!sc && (
          <div>
            <p className="muted-note" style={{ margin: "2px 0 8px" }}>
              Creating a scenario does not run a simulation or produce hazard results.
            </p>
            {(disaster.scenarioTypes.length > 0 ? disaster.scenarioTypes : []).map((meta) => (
              <div key={meta.scenario_type} className="traffic-list-item" style={{ cursor: "default" }}>
                <div className="traffic-item-top">
                  <span>{meta.label}</span>
                  <span className="disaster-badge framework">{meta.planned_step.includes("Active") ? "Screening" : "Placeholder"}</span>
                </div>
                <div className="traffic-item-meta">{meta.description}</div>
              </div>
            ))}
          </div>
        )}

        {sc && tab === "overview" && (
          <>
            <LifecycleSection collapsed={["FLOOD", "FIRE", "EARTHQUAKE"].includes(sc.scenario_type)}>
            <div className="disaster-lifecycle-bar">
              <button
                type="button"
                className="btn"
                style={{ height: 24, fontSize: 10, padding: "0 6px" }}
                disabled={!canValidate || disaster.loading}
                onClick={() => void disaster.validateActive()}
                title="Validate scenario config & resource limits"
              >
                <CheckCircle2 size={11} /> Validate
              </button>
              {canResume ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ height: 24, fontSize: 10, padding: "0 6px" }}
                  disabled={disaster.loading}
                  onClick={() => void disaster.runAction("resume")}
                  aria-label="Resume disaster scenario"
                >
                  <Play size={11} /> Resume
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ height: 24, fontSize: 10, padding: "0 6px" }}
                  disabled={!canStart || disaster.loading}
                  onClick={() => void disaster.runAction("start")}
                  aria-label="Start disaster scenario"
                >
                  <Play size={11} /> Start
                </button>
              )}
              <button
                type="button"
                className="btn"
                style={{ height: 24, padding: "0 5px" }}
                disabled={!canPause || disaster.loading}
                onClick={() => void disaster.runAction("pause")}
                aria-label="Pause disaster scenario"
                title="Pause"
              >
                <Pause size={11} />
              </button>
              <button
                type="button"
                className="btn"
                style={{ height: 24, padding: "0 5px" }}
                disabled={!canStep || disaster.loading}
                onClick={() => void disaster.runAction("step")}
                aria-label="Step disaster scenario"
                title="Execute one fixed time step"
              >
                <StepForward size={11} />
              </button>
              <button
                type="button"
                className="btn"
                style={{ height: 24, padding: "0 5px" }}
                disabled={!canReset || disaster.loading}
                onClick={() => void disaster.runAction("reset")}
                aria-label="Reset disaster scenario"
                title="Reset to t=0"
              >
                <RotateCcw size={11} />
              </button>
              <button
                type="button"
                className="btn"
                style={{ height: 24, padding: "0 5px" }}
                disabled={!canStop || disaster.loading}
                onClick={() => void disaster.runAction("stop")}
                aria-label="Stop disaster scenario"
                title="Stop & release state"
              >
                <Square size={11} />
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                style={{ height: 24, padding: "0 4px" }}
                disabled={disaster.loading}
                onClick={() => void disaster.deleteActive()}
                aria-label="Delete disaster scenario"
                title="Delete scenario"
              >
                <Trash2 size={11} />
              </button>
            </div>
            </LifecycleSection>

            {(sc.scenario_type === "FIRE" && fire) || (sc.scenario_type === "EARTHQUAKE" && earthquake) ? (
              <>
                <div className="kv-row">
                  <span className="kv-key" title="Scenario status">
                    Lifecycle
                  </span>
                  <span className="kv-value">
                    <span className={`disaster-badge status-${sc.status}`}>{sc.status.toUpperCase()}</span>{" "}
                    <span className="mono" style={{ fontSize: 9.5, color: "var(--text-muted)" }}>
                      seed={sc.config.random_seed}
                    </span>
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Location / Area</span>
                  <span className="kv-value">
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ height: 18, padding: "0 3px", fontSize: 11 }}
                      onClick={() => onFocusCoords?.(sc.center_lat, sc.center_lon)}
                    >
                      {sc.location_name} ({sc.area_km2.toFixed(2)} km²)
                    </button>
                  </span>
                </div>
              </>
            ) : (
              <>
                <div className="kv-row">
                  <span className="kv-key">Status</span>
                  <span className="kv-value">
                    <span className={`disaster-badge status-${sc.status}`}>{sc.status.toUpperCase()}</span>
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Type / Model</span>
                  <span className="kv-value mono">{sc.scenario_type} · {sc.model_version}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Location / Area</span>
                  <span className="kv-value">
                    <button
                      type="button"
                      className="btn btn-ghost"
                      style={{ height: 18, padding: "0 3px", fontSize: 11 }}
                      onClick={() => onFocusCoords?.(sc.center_lat, sc.center_lon)}
                    >
                      {sc.location_name} ({sc.area_km2.toFixed(2)} km²)
                    </button>
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Sim Time / Steps</span>
                  <span className="kv-value mono">
                    {sc.sim_time_s.toFixed(1)}s / {sc.config.max_duration_s}s ({sc.step_count} steps)
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Time Step / Seed</span>
                  <span className="kv-value mono">dt={sc.config.time_step_s}s · seed={sc.config.random_seed}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">RNG Digest</span>
                  <span className="kv-value mono">{sc.rng_state_digest}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Hazard Outputs</span>
                  <span className="kv-value">
                    {sc.scenario_type === "FLOOD" ? (
                      <span className="env-prov-badge estimated">FLOOD SCREENING</span>
                    ) : (
                      <>
                        UNAVAILABLE <span className="env-prov-badge unavailable">PLACEHOLDER</span>
                      </>
                    )}
                  </span>
                </div>
              </>
            )}

            {sc.scenario_type === "FLOOD" && flood && (
              <FloodWorkspace
                flood={flood}
                onComputeExposure={() => onComputeFloodExposure?.()}
                onSelectBuildingId={onSelectBuildingId}
              />
            )}

            {sc.scenario_type === "FIRE" && fire && (
              <FireWorkspace
                fire={fire}
                onPrepareGrid={(fd) => onPrepareFireGrid?.(fd)}
                onComputeExposure={() => onComputeFireExposure?.()}
                onSelectBuildingId={onSelectBuildingId}
              />
            )}

            {sc.scenario_type === "EVACUATION" && (
              <EvacuationWorkspace key={sc.scenario_id} scenario={sc} scenarios={disaster.scenarios} />
            )}

            {sc.scenario_type === "EARTHQUAKE" && earthquake && (
              <EarthquakeWorkspace
                earthquake={earthquake}
                onPrepareGrid={() => onPrepareEarthquakeGrid?.()}
                onSelectBuildingId={onSelectBuildingId}
              />
            )}

            <div className="inspector-source-note" style={{ marginTop: 6 }}>
              <div style={{ fontSize: 10, fontWeight: 600 }}>Assumptions &amp; Limitations</div>
              <ul className="disaster-list">
                {sc.assumptions.map((a, i) => (
                  <li key={`a-${i}`}>{a}</li>
                ))}
                {sc.limitations.map((l, i) => (
                  <li key={`l-${i}`}>{l}</li>
                ))}
              </ul>
            </div>
          </>
        )}

        {sc && tab === "events" && (
          <div className="traffic-list">
            {disaster.events.length === 0 ? (
              <p className="muted-note">No events logged yet.</p>
            ) : (
              [...disaster.events].reverse().map((ev) => (
                <div key={ev.seq} className="traffic-list-item" style={{ cursor: "default" }}>
                  <div className="traffic-item-top">
                    <span>#{ev.seq} · {ev.event_type}</span>
                    <span className="mono">{ev.sim_time_s.toFixed(1)}s</span>
                  </div>
                  <div className="traffic-item-meta">{ev.message}</div>
                </div>
              ))
            )}
          </div>
        )}

        {sc && tab === "inputs" && (
          <div className="traffic-list">
            {sc.input_refs.map((ref) => (
              <div key={ref.input_id} className="traffic-list-item" style={{ cursor: "default" }}>
                <div className="traffic-item-top">
                  <span>{ref.label}</span>
                  <span className={`env-prov-badge ${ref.provenance}`}>{ref.provenance.toUpperCase()}</span>
                </div>
                <div className="traffic-item-meta">
                  {ref.available ? "Interface Ready" : "Unavailable"} · Unit: {ref.unit}
                </div>
                <div className="traffic-item-meta">{ref.source}</div>
                <div className="traffic-item-meta">{ref.note}</div>
              </div>
            ))}
          </div>
        )}

        {tab === "limits" && disaster.status && (
          <>
            <div className="kv-row">
              <span className="kv-key">Execution Mode</span>
              <span className="kv-value mono">{disaster.status.resource_limits.execution_mode}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Max Area</span>
              <span className="kv-value">{disaster.status.resource_limits.max_area_km2} km²</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Max Duration</span>
              <span className="kv-value">{disaster.status.resource_limits.max_duration_s} s</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Time Step Range</span>
              <span className="kv-value">
                {disaster.status.resource_limits.min_time_step_s}–{disaster.status.resource_limits.max_time_step_s} s
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Max Objects</span>
              <span className="kv-value">{disaster.status.resource_limits.max_objects}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Max Concurrent</span>
              <span className="kv-value">{disaster.status.resource_limits.max_concurrent_scenarios}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Max Event History</span>
              <span className="kv-value">{disaster.status.resource_limits.max_event_history}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Max Update Rate</span>
              <span className="kv-value">{disaster.status.resource_limits.max_update_hz} Hz</span>
            </div>
          </>
        )}
      </div>

      <div className="env-attribution-bar">
        Flood, fire and earthquake results are screening estimates, not validated forecasts. Evacuation is a placeholder.
      </div>
    </aside>
  );
}
