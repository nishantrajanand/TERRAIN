import { useEffect, useState } from "react";
import { Mountain, Play, RotateCcw, StepForward } from "lucide-react";
import { ScreeningFeedback } from "@/components/disaster/ScreeningFeedback";
import type { UseFloodScreeningResult } from "@/hooks/useFloodScreening";
import type { FloodType } from "@/types/flood";

type FloodTab = "overview" | "configure" | "map" | "buildings" | "roads" | "diagnostics";

interface FloodWorkspaceProps {
  flood: UseFloodScreeningResult;
  onComputeExposure: () => void;
  onSelectBuildingId?: (buildingId: string) => void;
}

export function FloodWorkspace({
  flood,
  onComputeExposure,
  onSelectBuildingId,
}: FloodWorkspaceProps) {
  const [tab, setTab] = useState<FloodTab>("overview");
  const [floodType, setFloodType] = useState<FloodType>("PLUVIAL");
  const [rainMmHr, setRainMmHr] = useState("45");
  const [rainMin, setRainMin] = useState("60");
  const [waterLevelM, setWaterLevelM] = useState("560");
  const [infiltration, setInfiltration] = useState("5");
  const [gridRes, setGridRes] = useState("65");
  const [timeStep, setTimeStep] = useState("60");
  const [durationS, setDurationS] = useState("3600");
  const [useLiveRain, setUseLiveRain] = useState(false);

  const st = flood.state;
  const diag = flood.diagnostics;

  // Each scenario shows its own applied settings, or the defaults if it has none.
  useEffect(() => {
    const cfg = flood.appliedConfig;
    setFloodType(cfg?.flood_type ?? "PLUVIAL");
    setRainMmHr(String(cfg?.rainfall_intensity_mm_hr ?? 45));
    setRainMin(String(cfg?.rainfall_duration_min ?? 60));
    setWaterLevelM(String(cfg?.water_level_m ?? 560));
    setInfiltration(String(cfg?.infiltration_mm_hr ?? 5));
    setGridRes(String(cfg?.grid_resolution_m ?? 65));
    setTimeStep(String(cfg?.time_step_s ?? 60));
    setDurationS(String(cfg?.max_duration_s ?? 3600));
    setUseLiveRain(cfg?.use_live_rainfall ?? false);
    // Re-run only on a scenario change, so unapplied edits are not overwritten.
  }, [flood.scenarioId]);

  async function handleSaveConfig() {
    const wl = floodType === "WATER_LEVEL" ? Number.parseFloat(waterLevelM) : null;
    await flood.configure({
      flood_type: floodType,
      rainfall_intensity_mm_hr: Math.max(0, Number.parseFloat(rainMmHr) || 0),
      rainfall_duration_min: Math.max(0, Number.parseFloat(rainMin) || 0),
      use_live_rainfall: useLiveRain,
      water_level_m: wl !== null && Number.isFinite(wl) ? wl : null,
      infiltration_mm_hr: Math.max(0, Number.parseFloat(infiltration) || 0),
      grid_resolution_m: Math.max(25, Math.min(250, Number.parseFloat(gridRes) || 65)),
      time_step_s: Math.max(1, Math.min(300, Number.parseFloat(timeStep) || 60)),
      max_duration_s: Math.max(10, Number.parseFloat(durationS) || 3600),
    });
  }

  return (
    <div style={{ marginTop: 6 }}>
      <div className="disaster-badge framework" style={{ display: "block", marginBottom: 6, fontSize: 9 }}>
        Terrain-based flood screening. Not a validated hydrodynamic flood forecast.
      </div>

      <div className="disaster-lifecycle-bar">
        <button
          type="button"
          className="btn"
          style={{ height: 24, fontSize: 10, padding: "0 6px" }}
          disabled={flood.loading}
          onClick={() => void flood.prepareTerrain()}
        >
          <Mountain size={11} /> Terrain
        </button>
        <button
          type="button"
          className="btn btn-primary"
          style={{ height: 24, fontSize: 10, padding: "0 6px" }}
          disabled={flood.loading || !diag?.terrain || diag.terrain.valid_cells === 0}
          onClick={() => void flood.run(20)}
        >
          <Play size={11} /> Run
        </button>
        <button
          type="button"
          className="btn"
          style={{ height: 24, padding: "0 5px" }}
          disabled={flood.loading || !diag?.terrain || diag.terrain.valid_cells === 0}
          onClick={() => void flood.step()}
          title="Step flood screening"
          aria-label="Step flood screening"
        >
          <StepForward size={11} /> Step
        </button>
        <button
          type="button"
          className="btn"
          style={{ height: 24, padding: "0 5px" }}
          disabled={flood.loading}
          onClick={() => void flood.reset()}
          title="Reset flood depths"
          aria-label="Reset flood depths"
        >
          <RotateCcw size={11} /> Reset
        </button>
      </div>

      <ScreeningFeedback loading={flood.loading} error={flood.error} notice={flood.notice} />
      {flood.renderStatus && <p aria-label="Map status" style={{ fontSize: 10.5, margin: "0 0 6px" }}>{flood.renderStatus}</p>}

      <div className="disaster-tabs" style={{ gridTemplateColumns: "repeat(6, 1fr)", marginBottom: 6 }}>
        {(
          [
            ["overview", "Over"],
            ["configure", "Cfg"],
            ["map", "Map"],
            ["buildings", "Bldg"],
            ["roads", "Road"],
            ["diagnostics", "Diag"],
          ] as [FloodTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`env-tab ${tab === id ? "active" : ""}`}
            style={{ fontSize: 9.5 }}
            onClick={() => setTab(id)}
            title={({ Over: "Overview", Cfg: "Configuration", Bldg: "Buildings", Road: "Roads", Diag: "Diagnostics", Infra: "Infrastructure", Prov: "Provenance", Shake: "Shaking" } as Record<string, string>)[label] ?? label}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "overview" && st && (
        <>
          <div className="kv-row">
            <span className="kv-key">Model Status</span>
            <span className="kv-value">
              <span className={`disaster-badge status-${st.model_status === "COMPLETED" ? "completed" : st.model_status === "DATA UNAVAILABLE" ? "error" : "validated"}`}>
                {st.model_status}
              </span>
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Mode / Time</span>
            <span className="kv-value mono">{st.flood_type} · {st.sim_time_s}s ({st.step_count} steps)</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Inundated Area</span>
            <span className="kv-value mono">{st.inundated_area_km2.toFixed(3)} km² ({st.inundated_cells} cells)</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Max / Mean Depth</span>
            <span className="kv-value mono">
              {st.max_depth_m !== null ? `${st.max_depth_m.toFixed(2)} m` : "—"} / {st.mean_depth_m !== null ? `${st.mean_depth_m.toFixed(2)} m` : "—"}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Inund. Vol (&ge;0.05 m)</span>
            <span className="kv-value mono">
              {Math.round(st.total_volume_m3).toLocaleString()} m³
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Balance Residual</span>
            <span className="kv-value mono">
              {(st.water_balance?.mass_balance_residual_m3 ?? 0).toFixed(2)} m³
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">DEM Coverage</span>
            <span className="kv-value mono">{st.terrain_coverage_pct}% (grid {st.terrain_resolution_m ?? "—"} m)</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Provenance</span>
            <span className="kv-value">
              <span className={`env-prov-badge ${st.provenance}`}>{st.provenance.toUpperCase()}</span>
            </span>
          </div>

          <div className="env-marker-legend" style={{ marginTop: 6 }}>
            <div style={{ fontWeight: 600, fontSize: 9.5, marginBottom: 2 }}>Estimated Depth Legend (m)</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {st.legend.map((l) => (
                <span key={l.category} style={{ fontSize: 9 }}>
                  <i className="env-dot" style={{ background: l.color, borderRadius: 1 }} />
                  {l.label} {l.max_m !== null ? `${l.min_m}–${l.max_m}` : `>${l.min_m}`}
                </span>
              ))}
            </div>
          </div>
        </>
      )}

      {tab === "configure" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Flood Type</span>
            <select
              aria-label="Flood type selector"
              value={floodType}
              onChange={(e) => setFloodType(e.target.value as FloodType)}
              className="disaster-select"
              style={{ width: 130, flex: "none" }}
            >
              <option value="PLUVIAL">PLUVIAL (Rain)</option>
              <option value="WATER_LEVEL">WATER_LEVEL</option>
            </select>
          </label>
          {floodType === "PLUVIAL" ? (
            <>
              <label className="kv-row" style={{ fontSize: 10 }}>
                <span>Rainfall (mm/hr)</span>
                <input className="disaster-seed-input" type="number" min={0} value={rainMmHr} onChange={(e) => setRainMmHr(e.target.value)} />
              </label>
              <label className="kv-row" style={{ fontSize: 10 }}>
                <span>Duration (min)</span>
                <input className="disaster-seed-input" type="number" min={0} value={rainMin} onChange={(e) => setRainMin(e.target.value)} />
              </label>
              <label style={{ fontSize: 10, display: "flex", gap: 4, alignItems: "center" }}>
                <input type="checkbox" checked={useLiveRain} onChange={(e) => setUseLiveRain(e.target.checked)} />
                Use Open-Meteo precipitation (forecast/est.)
              </label>
            </>
          ) : (
            <label className="kv-row" style={{ fontSize: 10 }}>
              <span>Water Level (m MSL)</span>
              <input className="disaster-seed-input" type="number" value={waterLevelM} onChange={(e) => setWaterLevelM(e.target.value)} />
            </label>
          )}
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Infiltration (mm/hr)</span>
            <input className="disaster-seed-input" type="number" min={0} value={infiltration} onChange={(e) => setInfiltration(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Grid Res (m)</span>
            <input className="disaster-seed-input" type="number" min={25} max={250} value={gridRes} onChange={(e) => setGridRes(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Time Step (s)</span>
            <input className="disaster-seed-input" type="number" min={1} max={300} value={timeStep} onChange={(e) => setTimeStep(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Max Duration (s)</span>
            <input className="disaster-seed-input" type="number" min={10} value={durationS} onChange={(e) => setDurationS(e.target.value)} />
          </label>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 24, fontSize: 10.5, marginTop: 4 }}
            disabled={flood.loading}
            onClick={() => void handleSaveConfig()}
          >
            Apply Flood Config
          </button>
        </div>
      )}

      {tab === "map" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 10.5 }}>
          {(
            [
              ["extent", "Flood Extent"],
              ["depthColors", "Water Depth Categories"],
              ["flowDirections", "D8 Flow Direction Arrows"],
              ["buildingExposure", "Building Exposure Markers"],
              ["roadExposure", "Road Exposure Markers"],
            ] as [keyof typeof flood.toggles, string][]
          ).map(([k, lbl]) => (
            <label key={k} style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={flood.toggles[k]}
                onChange={(e) => flood.setToggle(k, e.target.checked)}
              />
              {lbl}
            </label>
          ))}
        </div>
      )}

      {tab === "buildings" && (
        <div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 24, fontSize: 10, width: "100%", marginBottom: 6 }}
            disabled={flood.loading || !diag?.terrain || diag.terrain.valid_cells === 0}
            onClick={onComputeExposure}
          >
            Screen Building &amp; Road Exposure
          </button>
          {flood.exposure ? (
            <>
              <div className="kv-row">
                <span className="kv-key">Potentially Exposed</span>
                <span className="kv-value mono">
                  {flood.exposure.exposed_buildings_count} / {flood.exposure.total_buildings_checked}
                </span>
              </div>
              {flood.exposure.buildings.filter((b) => b.exposed).slice(0, 12).map((b) => (
                <button
                  key={b.building_id}
                  type="button"
                  className="traffic-list-item"
                  onClick={() => onSelectBuildingId?.(b.building_id)}
                >
                  <div className="traffic-item-top">
                    <span>{b.name ?? b.building_id}</span>
                    <span className="env-prov-badge estimated">{b.exposure_category.toUpperCase()}</span>
                  </div>
                  <div className="traffic-item-meta mono">
                    Est. depth: {b.estimated_depth_m?.toFixed(2) ?? "—"} m · Elev: {b.terrain_elevation_m ?? "—"} m
                  </div>
                </button>
              ))}
            </>
          ) : (
            <p className="muted-note">Run screening and click Screen to inspect building exposure.</p>
          )}
        </div>
      )}

      {tab === "roads" && (
        <div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 24, fontSize: 10, width: "100%", marginBottom: 6 }}
            disabled={flood.loading || !diag?.terrain || diag.terrain.valid_cells === 0}
            onClick={onComputeExposure}
          >
            Screen Building &amp; Road Exposure
          </button>
          {flood.exposure ? (
            <>
              <div className="kv-row">
                <span className="kv-key">Potentially Exposed</span>
                <span className="kv-value mono">
                  {flood.exposure.exposed_roads_count} / {flood.exposure.total_roads_checked}
                </span>
              </div>
              <p className="muted-note" style={{ fontSize: 9.5 }}>
                Centroid-to-cell screening (&gt;= 0.05 m) — does not sweep full road segments or close roads.
              </p>
              {flood.exposure.roads.filter((r) => r.exposed).slice(0, 12).map((r) => (
                <div key={r.road_id} className="traffic-list-item" style={{ cursor: "default" }}>
                  <div className="traffic-item-top">
                    <span>{r.name ?? r.road_id}</span>
                    <span className="env-prov-badge estimated">{r.exposure_category.toUpperCase()}</span>
                  </div>
                  <div className="traffic-item-meta mono">
                    {r.road_class ?? "road"} · Est. depth: {r.estimated_depth_m?.toFixed(2) ?? "—"} m
                  </div>
                </div>
              ))}
            </>
          ) : (
            <p className="muted-note">Run screening and click Screen to inspect road exposure.</p>
          )}
        </div>
      )}

      {tab === "diagnostics" && diag && (
        <>
          <div className="kv-row">
            <span className="kv-key">Model</span>
            <span className="kv-value mono">{diag.model_version}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Compute Time</span>
            <span className="kv-value mono">{diag.computation_ms} ms</span>
          </div>
          {diag.terrain && (
            <>
              <div className="kv-row">
                <span className="kv-key">Source DEM Res</span>
                <span className="kv-value mono">~{diag.terrain.source_dem_resolution_m ?? diag.terrain.native_resolution_m} m/px (z={diag.terrain.tile_zoom})</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Grid Spacing</span>
                <span className="kv-value mono">
                  {diag.terrain.grid_cell_height_m ?? diag.terrain.grid_resolution_m}×{diag.terrain.grid_cell_width_m ?? diag.terrain.grid_resolution_m} m ({diag.terrain.is_downsampled ? "downsampled" : "resampled"})
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Footprint / BBox</span>
                <span className="kv-value mono">
                  {diag.terrain.grid_footprint_km2 ?? "—"} / {diag.terrain.bbox_area_km2 ?? "—"} km²
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Grid Cells</span>
                <span className="kv-value mono">
                  {diag.terrain.rows}×{diag.terrain.cols} ({diag.terrain.valid_cells} valid / {diag.terrain.missing_cells} missing)
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Elev Range</span>
                <span className="kv-value mono">
                  {diag.terrain.min_elevation_m ?? "—"}–{diag.terrain.max_elevation_m ?? "—"} m
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Noise Pits Filled</span>
                <span className="kv-value mono">{diag.terrain.pits_filled}</span>
              </div>
            </>
          )}
          {diag.rainfall && (
            <div className="kv-row">
              <span className="kv-key">Rainfall Source</span>
              <span className="kv-value">{diag.rainfall.source_type} ({diag.rainfall.intensity_mm_hr} mm/hr)</span>
            </div>
          )}
          <div className="inspector-source-note" style={{ marginTop: 6 }}>
            <div style={{ fontSize: 10, fontWeight: 600 }}>Missing Inputs</div>
            <ul className="disaster-list">
              {diag.missing_inputs.map((m, i) => (
                <li key={i}>{m}</li>
              ))}
            </ul>
          </div>
        </>
      )}
    </div>
  );
}
