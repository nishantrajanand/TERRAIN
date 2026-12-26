import { useState } from "react";
import {
  Activity,
  Car,
  Pause,
  Play,
  RotateCcw,
  Square,
  StepForward,
  TrafficCone,
  X,
} from "lucide-react";
import type { UseTrafficSimulationResult } from "@/hooks/useTrafficSimulation";
import type { AreaDataResponse } from "@/types/geography";
import type { DemandLevel, PlaybackSpeed } from "@/types/traffic";

type TrafficTab = "overview" | "roads" | "vehicle" | "signals";

interface TrafficPanelProps {
  traffic: UseTrafficSimulationResult;
  areaData: AreaDataResponse | null;
  locationName?: string | null;
  onClose: () => void;
  onOpenAnalytics: () => void;
  onFocusCoords?: (lat: number, lon: number) => void;
}

const SPEEDS: PlaybackSpeed[] = [0.5, 1, 2, 5, 10];
const DEMANDS: DemandLevel[] = ["low", "medium", "high", "custom"];

export function TrafficPanel({
  traffic,
  areaData,
  locationName,
  onClose,
  onOpenAnalytics,
  onFocusCoords,
}: TrafficPanelProps) {
  const [tab, setTab] = useState<TrafficTab>("overview");
  const sim = traffic.simState;
  const ov = sim?.overview;
  const net = traffic.networkSummary;
  const networkMatchesCity = Boolean(
    net?.built && (!locationName || !net.location_name || net.location_name === locationName),
  );
  const running = networkMatchesCity && sim?.status === "running";
  const paused = networkMatchesCity && sim?.status === "paused";
  const selectedVehicle = networkMatchesCity
    ? sim?.vehicles.find((v) => v.id === traffic.selectedVehicleId) ?? null
    : null;

  return (
    <aside className="traffic-panel" aria-label="Traffic intelligence and simulation">
      <div className="layer-manager-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <TrafficCone size={13} color="var(--accent)" />
          <span>Traffic Simulation</span>
          <span className="traffic-sim-badge" title="All traffic data is locally simulated — not live real-world traffic">
            SIMULATED
          </span>
        </div>
        <button
          type="button"
          className="btn btn-ghost"
          style={{ height: 20, padding: "0 4px" }}
          onClick={onClose}
          aria-label="Close traffic panel"
        >
          <X size={13} />
        </button>
      </div>

      {/* Controls */}
      <div className="traffic-controls-box">
        <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginBottom: 6 }}>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 26, fontSize: 11, flex: 1 }}
            disabled={traffic.loading || !areaData || areaData.roads.length === 0}
            onClick={() => void traffic.buildNetwork(areaData, locationName)}
          >
            {networkMatchesCity ? "Rebuild Network" : `Build Network${locationName ? ` (${locationName})` : ""}`}
          </button>
          <button
            type="button"
            className="btn"
            style={{ height: 26, fontSize: 11 }}
            onClick={onOpenAnalytics}
          >
            <Activity size={11} />
            Analytics
          </button>
        </div>

        <div className="traffic-playback-row">
          {!running && !paused ? (
            <button
              type="button"
              className="btn btn-primary"
              style={{ height: 25, fontSize: 11, padding: "0 8px" }}
              disabled={traffic.loading || !networkMatchesCity}
              onClick={() => void traffic.start()}
              aria-label="Start traffic simulation"
            >
              <Play size={11} /> Start
            </button>
          ) : running ? (
            <button
              type="button"
              className="btn"
              style={{ height: 25, fontSize: 11, padding: "0 8px" }}
              onClick={() => void traffic.pause()}
              aria-label="Pause traffic simulation"
            >
              <Pause size={11} /> Pause
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              style={{ height: 25, fontSize: 11, padding: "0 8px" }}
              onClick={() => void traffic.resume()}
              aria-label="Resume traffic simulation"
            >
              <Play size={11} /> Resume
            </button>
          )}
          <button
            type="button"
            className="btn"
            style={{ height: 25, padding: "0 6px" }}
            disabled={!running && !paused}
            onClick={() => void traffic.stop()}
            aria-label="Stop traffic simulation"
            title="Stop"
          >
            <Square size={11} />
          </button>
          <button
            type="button"
            className="btn"
            style={{ height: 25, padding: "0 6px" }}
            disabled={!sim || sim.status === "idle" || sim.status === "completed"}
            onClick={() => void traffic.stepOnce(1)}
            aria-label="Single step traffic simulation"
            title="Step +1"
          >
            <StepForward size={11} />
          </button>
          <button
            type="button"
            className="btn"
            style={{ height: 25, padding: "0 6px" }}
            disabled={!sim}
            onClick={() => void traffic.reset()}
            aria-label="Reset traffic simulation"
            title="Reset"
          >
            <RotateCcw size={11} />
          </button>
          <span className="mono traffic-clock">
            t={sim ? sim.sim_time_s.toFixed(1) : "0.0"}s
          </span>
        </div>

        <div className="traffic-config-grid">
          <label className="traffic-field">
            <span>Demand</span>
            <select
              value={traffic.demandLevel}
              onChange={(e) => traffic.setDemandLevel(e.target.value as DemandLevel)}
              aria-label="Traffic demand level"
            >
              {DEMANDS.map((d) => (
                <option key={d} value={d}>
                  {d.charAt(0).toUpperCase() + d.slice(1)}
                </option>
              ))}
            </select>
          </label>
          <label className="traffic-field">
            <span>Speed</span>
            <select
              value={traffic.playbackSpeed}
              onChange={(e) => traffic.setPlaybackSpeed(Number(e.target.value) as PlaybackSpeed)}
              aria-label="Simulation playback speed"
            >
              {SPEEDS.map((s) => (
                <option key={s} value={s}>
                  {s}x
                </option>
              ))}
            </select>
          </label>
          <label className="traffic-field">
            <span>Seed</span>
            <input
              type="number"
              min={0}
              value={traffic.seed}
              onChange={(e) => traffic.setSeed(Math.max(0, Number(e.target.value) || 0))}
              aria-label="Simulation random seed"
            />
          </label>
          {traffic.demandLevel === "custom" ? (
            <label className="traffic-field">
              <span>Veh</span>
              <input
                type="number"
                min={1}
                max={260}
                value={traffic.customCount}
                onChange={(e) => traffic.setCustomCount(Math.max(1, Math.min(260, Number(e.target.value) || 60)))}
                aria-label="Custom vehicle count"
              />
            </label>
          ) : (
            <label className="traffic-field">
              <span>Dur (s)</span>
              <input
                type="number"
                min={30}
                max={7200}
                value={traffic.durationS}
                onChange={(e) => traffic.setDurationS(Math.max(30, Math.min(7200, Number(e.target.value) || 600)))}
                aria-label="Simulation duration seconds"
              />
            </label>
          )}
        </div>

        <div className="traffic-toggles-row">
          <label>
            <input
              type="checkbox"
              checked={traffic.trafficVisible}
              onChange={(e) => traffic.setTrafficVisible(e.target.checked)}
            />
            Vehicles
          </label>
          <label>
            <input
              type="checkbox"
              checked={traffic.congestionVisible}
              onChange={(e) => traffic.setCongestionVisible(e.target.checked)}
            />
            Congestion
          </label>
          <label>
            <input
              type="checkbox"
              checked={traffic.signalsVisible}
              onChange={(e) => traffic.setSignalsVisible(e.target.checked)}
            />
            Signals
          </label>
        </div>

        {traffic.error && (
          <div className="traffic-error" role="alert">
            {traffic.error}
          </div>
        )}
      </div>

      {/* Sub-tabs */}
      <div className="traffic-tabs">
        {(
          [
            ["overview", "Overview"],
            ["roads", "Roads"],
            ["vehicle", "Vehicle"],
            ["signals", "Signals"],
          ] as [TrafficTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`traffic-tab ${tab === id ? "active" : ""}`}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="traffic-body">
        {tab === "overview" && (
          <>
            <div className="kv-row">
              <span className="kv-key">Engine</span>
              <span className="kv-value">
                Native ({traffic.status?.sumo.available ? "SUMO ready" : "SUMO not installed"})
              </span>
            </div>
            {networkMatchesCity && net ? (
              <>
                <div className="kv-row">
                  <span className="kv-key">Road Graph</span>
                  <span className="kv-value">
                    {net.node_count} nodes / {net.edge_count} edges
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Network Length</span>
                  <span className="kv-value">{net.total_length_km.toFixed(2)} km</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">One-way / Bridges</span>
                  <span className="kv-value">
                    {net.oneway_edge_count} / {net.bridge_edge_count}
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Signals (sim.)</span>
                  <span className="kv-value">{net.signalized_intersection_count}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Components</span>
                  <span className="kv-value">
                    {net.connected_components} (max {net.largest_component_nodes})
                  </span>
                </div>
              </>
            ) : (
              <p className="muted-note" style={{ margin: "4px 0" }}>
                Click <strong>Build Network</strong> to construct a directed road graph from the loaded city roads.
              </p>
            )}

            {networkMatchesCity && ov && (
              <div className="inspector-source-note" style={{ marginTop: 6 }}>
                <div className="kv-row">
                  <span className="kv-key">Status</span>
                  <span className="kv-value" style={{ textTransform: "uppercase" }}>
                    {sim?.status}
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Active / Gen.</span>
                  <span className="kv-value">
                    {ov.active_vehicles} / {ov.total_generated_vehicles}
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Completed</span>
                  <span className="kv-value">{ov.completed_vehicles}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Avg Speed</span>
                  <span className="kv-value">{ov.avg_speed_kph.toFixed(1)} km/h</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Avg Travel Time</span>
                  <span className="kv-value">{ov.avg_travel_time_s.toFixed(1)} s</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Traffic Flow</span>
                  <span className="kv-value">{ov.total_flow_vph.toFixed(0)} veh/h</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Congested Segs</span>
                  <span className="kv-value">{ov.congested_edge_count}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Max Queue</span>
                  <span className="kv-value">{ov.max_queue_length} veh</span>
                </div>
              </div>
            )}

            <p className="muted-note" style={{ fontSize: 10, marginTop: 6 }}>
              Simulated data only — not live real-world traffic. Signal timings and untagged speed/lane limits use documented estimates.
            </p>
          </>
        )}

        {tab === "roads" && (
          <>
            {sim && sim.roads.length > 0 ? (
              <div className="traffic-list">
                {sim.roads.slice(0, 18).map((r) => (
                  <button
                    key={r.edge_id}
                    type="button"
                    className={`traffic-list-item ${traffic.selectedEdgeId === r.edge_id ? "active" : ""}`}
                    onClick={() => {
                      traffic.setSelectedEdgeId(r.edge_id);
                      const mid = r.geometry[Math.floor(r.geometry.length / 2)];
                      if (mid) onFocusCoords?.(mid[1], mid[0]);
                    }}
                  >
                    <div className="traffic-item-top">
                      <span>{r.name}</span>
                      <span className={`cong-badge ${r.congestion_level}`}>{r.congestion_level}</span>
                    </div>
                    <div className="traffic-item-meta mono">
                      {r.road_class} · {r.vehicle_count} veh · {r.avg_speed_kph.toFixed(0)} km/h · util{" "}
                      {Math.round(r.utilization * 100)}% · q={r.queue_length}
                    </div>
                  </button>
                ))}
              </div>
            ) : (
              <p className="muted-note">Start the simulation to inspect road congestion and density.</p>
            )}
          </>
        )}

        {tab === "vehicle" && (
          <>
            {selectedVehicle ? (
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
                  <Car size={13} color="var(--accent)" />
                  <strong style={{ fontSize: 12 }}>{selectedVehicle.id}</strong>
                  <span className="location-option-type">{selectedVehicle.vehicle_type}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Status</span>
                  <span className="kv-value">{selectedVehicle.status.replace(/_/g, " ")}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Current Road</span>
                  <span className="kv-value">{selectedVehicle.current_road_name}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Speed</span>
                  <span className="kv-value">{selectedVehicle.speed_kph.toFixed(1)} km/h</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Origin</span>
                  <span className="kv-value mono">{selectedVehicle.origin_node}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Destination</span>
                  <span className="kv-value mono">{selectedVehicle.destination_node}</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Remaining</span>
                  <span className="kv-value">
                    {selectedVehicle.remaining_distance_m.toFixed(0)} m ({selectedVehicle.route_edge_ids.length} edges)
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">ETA</span>
                  <span className="kv-value">{selectedVehicle.eta_s.toFixed(1)} s</span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Wait Time</span>
                  <span className="kv-value">{selectedVehicle.waiting_s.toFixed(1)} s</span>
                </div>
                <button
                  type="button"
                  className="btn"
                  style={{ height: 24, fontSize: 10.5, marginTop: 6 }}
                  onClick={() => onFocusCoords?.(selectedVehicle.lat, selectedVehicle.lon)}
                >
                  Focus Camera on Vehicle
                </button>
              </div>
            ) : sim && sim.vehicles.length > 0 ? (
              <div className="traffic-list">
                <p className="muted-note" style={{ marginBottom: 4 }}>
                  Click any 3D vehicle on the map or pick one below to highlight its route:
                </p>
                {sim.vehicles.slice(0, 12).map((v) => (
                  <button
                    key={v.id}
                    type="button"
                    className="traffic-list-item"
                    onClick={() => {
                      traffic.setSelectedVehicleId(v.id);
                      onFocusCoords?.(v.lat, v.lon);
                    }}
                  >
                    <div className="traffic-item-top">
                      <span className="mono">{v.id} ({v.vehicle_type})</span>
                      <span>{v.speed_kph.toFixed(0)} km/h</span>
                    </div>
                    <div className="traffic-item-meta">{v.current_road_name}</div>
                  </button>
                ))}
              </div>
            ) : (
              <p className="muted-note">No active vehicles. Start the simulation to inspect vehicles.</p>
            )}
          </>
        )}

        {tab === "signals" && (
          <>
            {sim && sim.intersections.length > 0 ? (
              <div className="traffic-list">
                <p className="muted-note" style={{ fontSize: 10, marginBottom: 4 }}>
                  Simulated signal cycles (not live real-world signals).
                </p>
                {[...sim.intersections]
                  .sort((a, b) => b.queue_length - a.queue_length || b.throughput - a.throughput)
                  .slice(0, 15)
                  .map((s) => (
                    <button
                      key={s.intersection_id}
                      type="button"
                      className={`traffic-list-item ${traffic.selectedIntersectionId === s.intersection_id ? "active" : ""}`}
                      onClick={() => {
                        traffic.setSelectedIntersectionId(s.intersection_id);
                        onFocusCoords?.(s.lat, s.lon);
                      }}
                    >
                      <div className="traffic-item-top">
                        <span className="mono">{s.intersection_id}</span>
                        <span className="signal-pills">
                          <span className={`sig-dot ${s.phase_a_state}`} title={`Phase A: ${s.phase_a_state}`} />
                          <span className={`sig-dot ${s.phase_b_state}`} title={`Phase B: ${s.phase_b_state}`} />
                        </span>
                      </div>
                      <div className="traffic-item-meta mono">
                        q={s.queue_length} · wait {s.avg_wait_s.toFixed(1)}s · thru {s.throughput} · {s.cycle_remaining_s.toFixed(0)}s left
                      </div>
                    </button>
                  ))}
              </div>
            ) : (
              <p className="muted-note">Start the simulation to inspect signalized intersections.</p>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
