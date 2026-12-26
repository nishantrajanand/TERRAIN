import { useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import type { AreaDataResponse, CursorTelemetry } from "@/types/geography";
import type { SimulationStateResponse } from "@/types/traffic";

type BottomTab = "geography" | "timeline" | "analytics";

interface BottomPanelProps {
  telemetry: CursorTelemetry;
  areaData: AreaDataResponse | null;
  areaError: string | null;
  trafficState?: SimulationStateResponse | null;
  onOpenTrafficAnalytics?: () => void;
}

export function BottomPanel({
  telemetry,
  areaData,
  areaError,
  trafficState,
  onOpenTrafficAnalytics,
}: BottomPanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [activeTab, setActiveTab] = useState<BottomTab>("geography");

  const coordText =
    telemetry.lat !== null && telemetry.lon !== null
      ? `${telemetry.lat.toFixed(5)}, ${telemetry.lon.toFixed(5)}`
      : "—";

  const altText =
    telemetry.cameraHeightM !== null
      ? telemetry.cameraHeightM >= 1000
        ? `${(telemetry.cameraHeightM / 1000).toFixed(2)} km`
        : `${telemetry.cameraHeightM.toFixed(0)} m`
      : "—";

  const headingText =
    telemetry.headingDeg !== null ? `${((telemetry.headingDeg + 360) % 360).toFixed(0)}°` : "—";

  return (
    <section className="bottom-panel" aria-label="Coordinates, data sources, and simulation workspace">
      <div className="bottom-panel-header">
        <div className="bottom-tabs">
          <button
            type="button"
            className={`bottom-tab ${activeTab === "geography" ? "active" : ""}`}
            onClick={() => {
              setActiveTab("geography");
              setExpanded(true);
            }}
          >
            Geo Info
          </button>
          <button
            type="button"
            className={`bottom-tab ${activeTab === "timeline" ? "active" : ""}`}
            onClick={() => {
              setActiveTab("timeline");
              setExpanded(true);
            }}
          >
            Simulation Timeline
          </button>
          <button
            type="button"
            className={`bottom-tab ${activeTab === "analytics" ? "active" : ""}`}
            onClick={() => {
              setActiveTab("analytics");
              setExpanded(true);
            }}
          >
            Analytics
          </button>
        </div>

        <div className="telemetry-strip mono">
          <span>
            <span className="telemetry-key">COORD</span> {coordText}
          </span>
          <span>
            <span className="telemetry-key">ALT</span> {altText}
          </span>
          <span>
            <span className="telemetry-key">HDG</span> {headingText}
          </span>
          <span style={{ color: "var(--text-muted)" }}>
            {areaData
              ? `${areaData.provider.toUpperCase()}·${areaData.data_origin.toUpperCase()}${areaData.database_sync?.persisted ? "·DB" : ""}`
              : areaError
                ? "OSM·UNAVAILABLE"
                : "IDLE"}
          </span>
          <button
            type="button"
            className="btn btn-ghost"
            style={{ height: 22, padding: "0 5px" }}
            onClick={() => setExpanded((prev) => !prev)}
            aria-label={expanded ? "Collapse bottom workspace" : "Expand bottom workspace"}
          >
            {expanded ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="bottom-panel-body">
          {activeTab === "geography" && (
            <div style={{ width: "100%", display: "flex", justifyContent: "space-between", gap: 16 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 500, color: "var(--text-primary)" }}>
                  Data Source &amp; Coverage Metadata
                </div>
                <p className="muted-note" style={{ marginTop: 3 }}>
                  {areaError
                    ? areaError
                    : areaData
                      ? `${areaData.area_km2.toFixed(2)} km² · ${areaData.buildings.length} buildings · ${areaData.roads.length} roads · ${areaData.railways.length} rails · ${areaData.bridges.length} bridges · ${areaData.tunnels?.length ?? 0} tunnels · ${areaData.facilities?.length ?? 0} facilities · ${areaData.parks.length} parks · ${areaData.water.length} water`
                      : "Select a location to load real OpenStreetMap features."}
                </p>
                {areaData?.database_sync && (
                  <p className="muted-note" style={{ marginTop: 2 }}>
                    DB: {areaData.database_sync.message}
                  </p>
                )}
                {areaData && areaData.warnings.length > 0 && (
                  <p className="muted-note" style={{ color: "var(--status-warn)", marginTop: 3 }}>
                    {areaData.warnings[0]}
                  </p>
                )}
              </div>
              <div style={{ fontSize: 10.5, color: "var(--text-muted)", textAlign: "right", flexShrink: 0 }}>
                <div>© OpenStreetMap contributors</div>
                <div>Real / Estimated clearly labeled</div>
              </div>
            </div>
          )}

          {activeTab === "timeline" && (
            <div>
              <div style={{ fontSize: 12, fontWeight: 500, color: "var(--text-primary)" }}>
                Traffic Simulation Timeline (Simulated Data)
              </div>
              <p className="muted-note" style={{ marginTop: 3 }}>
                {trafficState ? (
                  <>
                    Status: <strong style={{ textTransform: "uppercase" }}>{trafficState.status}</strong>{" "}
                    · t={trafficState.sim_time_s.toFixed(1)}s / {trafficState.duration_s.toFixed(0)}s{" "}
                    · Seed {trafficState.seed} · {trafficState.overview.active_vehicles} active vehicles ·{" "}
                    {trafficState.overview.avg_speed_kph.toFixed(1)} km/h avg ·{" "}
                    {trafficState.overview.congested_edge_count} congested segment(s).
                  </>
                ) : (
                  <>
                    No active traffic simulation. Open the <strong>Traffic</strong> panel on the map, build the road network, and press Start.
                  </>
                )}
              </p>
            </div>
          )}

          {activeTab === "analytics" && (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", width: "100%", gap: 12 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 500, color: "var(--text-primary)" }}>
                  Traffic Analytics (Apache ECharts)
                </div>
                <p className="muted-note" style={{ marginTop: 3 }}>
                  {trafficState
                    ? `Live simulated flow: ${trafficState.overview.total_flow_vph.toFixed(0)} veh/h · Avg wait ${trafficState.overview.avg_wait_s.toFixed(1)} s · Max queue ${trafficState.overview.max_queue_length} veh.`
                    : "Start a traffic simulation to record speed, volume, congestion, travel time, and vehicle category charts."}
                </p>
              </div>
              {onOpenTrafficAnalytics && (
                <button type="button" className="btn" onClick={onOpenTrafficAnalytics}>
                  Open Charts
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
