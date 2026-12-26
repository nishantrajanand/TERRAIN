import { useState } from "react";
import { Flame, Play, RotateCcw, StepForward } from "lucide-react";
import { ScreeningFeedback } from "@/components/disaster/ScreeningFeedback";
import type { UseFireScreeningResult } from "@/hooks/useFireScreening";
import type { FireLayerToggles, FireScenarioMode, FireSpreadSeriesPoint } from "@/types/fire";

type FireTab = "overview" | "configure" | "map" | "heat" | "buildings" | "roads" | "diagnostics";

interface FireWorkspaceProps {
  fire: UseFireScreeningResult;
  onPrepareGrid: (fetchDem: boolean) => void;
  onComputeExposure: () => void;
  onSelectBuildingId?: (buildingId: string) => void;
}

function SpreadMiniChart({ series }: { series: FireSpreadSeriesPoint[] }) {
  if (series.length < 2) {
    return <p className="muted-note" style={{ fontSize: 9.5 }}>Run at least 2 steps to render spread area time-series.</p>;
  }
  const w = 260;
  const h = 68;
  const pad = 6;
  const maxArea = Math.max(0.001, ...series.map((p) => p.affected_area_km2));
  const toX = (i: number) => pad + (i / (series.length - 1)) * (w - pad * 2);
  const toY = (v: number) => h - pad - (v / maxArea) * (h - pad * 2);
  const affectedPts = series.map((p, i) => `${toX(i).toFixed(1)},${toY(p.affected_area_km2).toFixed(1)}`).join(" ");
  const burnedPts = series.map((p, i) => `${toX(i).toFixed(1)},${toY(p.burned_area_km2).toFixed(1)}`).join(" ");
  return (
    <div style={{ marginTop: 6 }}>
      <div style={{ fontSize: 9.5, fontWeight: 600, marginBottom: 2 }}>
        Affected / Burned Area Over Time (max {maxArea.toFixed(3)} km²)
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} width="100%" height={h} style={{ background: "#f8fafc", border: "1px solid var(--border-subtle)", borderRadius: 2 }}>
        <polyline fill="none" stroke="#ea580c" strokeWidth="1.8" points={affectedPts} />
        <polyline fill="none" stroke="#334155" strokeWidth="1.4" strokeDasharray="3,2" points={burnedPts} />
      </svg>
    </div>
  );
}

export function FireWorkspace({
  fire,
  onPrepareGrid,
  onComputeExposure,
  onSelectBuildingId,
}: FireWorkspaceProps) {
  const [tab, setTab] = useState<FireTab>("overview");
  const [mode, setMode] = useState<FireScenarioMode>("URBAN_FIRE");
  const [windSpeed, setWindSpeed] = useState("12");
  const [windFromDeg, setWindFromDeg] = useState("270");
  const [moisturePct, setMoisturePct] = useState("35");
  const [useLiveWeather, setUseLiveWeather] = useState(false);
  const [assumeUrban, setAssumeUrban] = useState(true);
  const [assumeVeg, setAssumeVeg] = useState(false);
  const [roadsAsBarriers, setRoadsAsBarriers] = useState(true);
  const [fetchDem, setFetchDem] = useState(false);
  const [gridRes, setGridRes] = useState("65");
  const [timeStep, setTimeStep] = useState("60");
  const [durationS, setDurationS] = useState("1200");
  const [seed, setSeed] = useState("42");

  const st = fire.state;
  const diag = fire.diagnostics;
  const heat = fire.heat;
  const gridReady = Boolean(diag?.grid);
  const canRun =
    gridReady &&
    (st?.mode === "HEAT_EXPOSURE" || (diag?.grid?.eligible_fuel_cells ?? 0) > 0) &&
    st?.model_status !== "STOPPED";

  async function handleApplyConfig() {
    await fire.configure({
      mode,
      wind_speed_kmh: Math.max(0, Math.min(150, Number.parseFloat(windSpeed) || 0)),
      wind_from_deg: ((Number.parseFloat(windFromDeg) || 0) % 360 + 360) % 360,
      fuel_moisture_pct: Math.max(5, Math.min(100, Number.parseFloat(moisturePct) || 35)),
      use_live_weather: useLiveWeather,
      assume_urban_fuel: assumeUrban,
      assume_vegetation_fuel: assumeVeg,
      roads_as_barriers: roadsAsBarriers,
      grid_resolution_m: Math.max(25, Math.min(250, Number.parseFloat(gridRes) || 65)),
      time_step_s: Math.max(1, Math.min(300, Number.parseFloat(timeStep) || 60)),
      max_duration_s: Math.max(10, Number.parseFloat(durationS) || 1200),
      random_seed: Math.max(0, Number.parseInt(seed, 10) || 42),
    });
  }

  return (
    <div style={{ marginTop: 6 }}>
      <div
        className="disaster-badge framework"
        role="note"
        style={{ display: "block", marginBottom: 6, fontSize: 9, lineHeight: 1.3 }}
      >
        Scenario-based fire and heat screening. Not a validated fire-spread forecast or structural safety assessment.
      </div>

      <div className="disaster-lifecycle-bar">
        <button
          type="button"
          className="btn"
          style={{ height: 24, fontSize: 10, padding: "0 6px" }}
          disabled={fire.loading}
          onClick={() => onPrepareGrid(fetchDem)}
        >
          <Flame size={11} /> Prepare Fuel
        </button>
        <button
          type="button"
          className="btn btn-primary"
          style={{ height: 24, fontSize: 10, padding: "0 6px" }}
          disabled={fire.loading || !canRun}
          onClick={() => void fire.run(12)}
        >
          <Play size={11} /> Run
        </button>
        <button
          type="button"
          className="btn"
          style={{ height: 24, padding: "0 5px" }}
          disabled={fire.loading || !canRun}
          onClick={() => void fire.step()}
          title="Step fire screening"
          aria-label="Step fire screening"
        >
          <StepForward size={11} /> Step
        </button>
        <button
          type="button"
          className="btn"
          style={{ height: 24, padding: "0 5px" }}
          disabled={fire.loading}
          onClick={() => void fire.reset()}
          title="Reset fire screening"
          aria-label="Reset fire screening"
        >
          <RotateCcw size={11} /> Reset
        </button>
      </div>

      <ScreeningFeedback loading={fire.loading} error={fire.error} notice={fire.notice} />

      <div className="disaster-tabs" style={{ gridTemplateColumns: "repeat(7, 1fr)", marginBottom: 6 }}>
        {(
          [
            ["overview", "Over"],
            ["configure", "Cfg"],
            ["map", "Map"],
            ["heat", "Heat"],
            ["buildings", "Bldg"],
            ["roads", "Road"],
            ["diagnostics", "Diag"],
          ] as [FireTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`env-tab ${tab === id ? "active" : ""}`}
            style={{ fontSize: 9, padding: "4px 1px" }}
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
            <span className="kv-key">Mode / Status</span>
            <span className="kv-value">
              <span className={`disaster-badge status-${st.model_status === "COMPLETED" ? "completed" : st.model_status === "DATA UNAVAILABLE" ? "error" : "validated"}`}>
                {st.model_status}
              </span>{" "}
              <span className="mono" style={{ fontSize: 9.5 }}>{st.mode}</span>
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Sim Time / Steps</span>
            <span className="kv-value mono">{st.sim_time_s}s ({st.step_count} steps)</span>
          </div>
          {st.ignition_points.length > 0 && (
            <div className="kv-row">
              <span className="kv-key">Ignition</span>
              <span className="kv-value mono" style={{ fontSize: 10 }}>
                {st.ignition_points[0].lat.toFixed(4)}, {st.ignition_points[0].lon.toFixed(4)}
              </span>
            </div>
          )}
          <div className="kv-row">
            <span className="kv-key">Active / Burned</span>
            <span className="kv-value mono">{st.active_burning_cells} / {st.burned_cells} cells</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Affected / Burned</span>
            <span className="kv-value mono">
              {st.affected_area_km2.toFixed(3)} / {st.burned_area_km2.toFixed(3)} km²
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Peak Heat Index</span>
            <span className="kv-value mono">{st.heat_peak_index.toFixed(1)} / 100 (rel.)</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Wind (from → to)</span>
            <span className="kv-value mono">
              {st.wind ? `${st.wind.wind_speed_kmh} km/h · ${st.wind.wind_from_deg}°→${st.wind.wind_to_deg}°` : "—"}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Provenance</span>
            <span className="kv-value">
              <span className={`env-prov-badge ${st.provenance.toLowerCase()}`}>{st.provenance}</span>
            </span>
          </div>
          {fire.spread && <SpreadMiniChart series={fire.spread.series} />}
        </>
      )}

      {tab === "configure" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Fire Mode</span>
            <select
              aria-label="Fire scenario mode"
              value={mode}
              onChange={(e) => setMode(e.target.value as FireScenarioMode)}
              className="disaster-select"
              style={{ width: 138, flex: "none" }}
            >
              <option value="URBAN_FIRE">URBAN_FIRE</option>
              <option value="VEGETATION_FIRE">VEGETATION_FIRE</option>
              <option value="HEAT_EXPOSURE">HEAT_EXPOSURE</option>
            </select>
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Wind Speed (km/h)</span>
            <input className="disaster-seed-input" type="number" min={0} max={150} value={windSpeed} onChange={(e) => setWindSpeed(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Wind FROM (°)</span>
            <input className="disaster-seed-input" type="number" min={0} max={360} value={windFromDeg} onChange={(e) => setWindFromDeg(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Fuel Moisture (%)</span>
            <input className="disaster-seed-input" type="number" min={5} max={100} value={moisturePct} onChange={(e) => setMoisturePct(e.target.value)} />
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
            <span>Duration (s)</span>
            <input className="disaster-seed-input" type="number" min={10} value={durationS} onChange={(e) => setDurationS(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Seed</span>
            <input className="disaster-seed-input" type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} />
          </label>
          <label style={{ fontSize: 9.5, display: "flex", gap: 4, alignItems: "center" }}>
            <input type="checkbox" checked={useLiveWeather} onChange={(e) => setUseLiveWeather(e.target.checked)} />
            Use Open-Meteo wind/temp/RH (ESTIMATED NWP)
          </label>
          <label style={{ fontSize: 9.5, display: "flex", gap: 4, alignItems: "center" }}>
            <input type="checkbox" checked={assumeUrban} onChange={(e) => setAssumeUrban(e.target.checked)} />
            Assume urban footprints fuel (USER_DEFINED)
          </label>
          <label style={{ fontSize: 9.5, display: "flex", gap: 4, alignItems: "center" }}>
            <input type="checkbox" checked={assumeVeg} onChange={(e) => setAssumeVeg(e.target.checked)} />
            Assume unmapped fuel if OSM missing (USER_DEFINED)
          </label>
          <label style={{ fontSize: 9.5, display: "flex", gap: 4, alignItems: "center" }}>
            <input type="checkbox" checked={roadsAsBarriers} onChange={(e) => setRoadsAsBarriers(e.target.checked)} />
            Arterial roads as non-fuel barriers
          </label>
          <label style={{ fontSize: 9.5, display: "flex", gap: 4, alignItems: "center" }}>
            <input type="checkbox" checked={fetchDem} onChange={(e) => setFetchDem(e.target.checked)} />
            Attach Terrarium z=12 DEM slope (optional)
          </label>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 24, fontSize: 10.5, marginTop: 4 }}
            disabled={fire.loading}
            onClick={() => void handleApplyConfig()}
          >
            Apply Fire Config
          </button>
        </div>
      )}

      {tab === "map" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 10.5 }}>
          {(
            [
              ["activeFire", "Active Fire & Front"],
              ["burnedArea", "Burned Area"],
              ["fuelEligibility", "Non-Fuel Barriers / Eligibility"],
              ["heatExposure", "Relative Heat Exposure (0–100)"],
              ["buildingExposure", "Building Exposure Markers"],
              ["roadExposure", "Road Exposure Markers"],
              ["windDirection", "Wind Direction Vector"],
            ] as [keyof FireLayerToggles, string][]
          ).map(([k, lbl]) => (
            <label key={k} style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={fire.toggles[k]}
                onChange={(e) => fire.setToggle(k, e.target.checked)}
              />
              {lbl}
            </label>
          ))}
        </div>
      )}

      {tab === "heat" && (
        <div>
          <p className="muted-note" style={{ fontSize: 9.5, marginBottom: 6 }}>
            Dimensionless relative screening index (0–100) — NOT air/flame temperature (°C) and NOT radiative flux (kW/m²).
          </p>
          {heat ? (
            <>
              <div className="kv-row">
                <span className="kv-key">Peak / Mean Index</span>
                <span className="kv-value mono">{heat.peak_index.toFixed(1)} / {heat.mean_exposed_index.toFixed(1)}</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Exposed Cells (&ge;15)</span>
                <span className="kv-value mono">{heat.exposed_cells}</span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Wind Stretch</span>
                <span className="kv-value">{heat.wind_stretch_applied ? "Applied (screening)" : "Off"}</span>
              </div>
              <div className="env-marker-legend" style={{ marginTop: 6 }}>
                <div style={{ fontWeight: 600, fontSize: 9.5, marginBottom: 2 }}>Relative Heat Index Legend</div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {heat.legend.map((l) => (
                    <span key={l.category} style={{ fontSize: 9 }}>
                      <i className="env-dot" style={{ background: l.color, borderRadius: 1 }} />
                      {l.label} {l.max_index !== null ? `${l.min_index}–${l.max_index}` : `>=${l.min_index}`}
                    </span>
                  ))}
                </div>
              </div>
              {fire.spread && <SpreadMiniChart series={fire.spread.series} />}
            </>
          ) : (
            <p className="muted-note">Prepare fuel grid and step/run to inspect relative heat screening.</p>
          )}
        </div>
      )}

      {tab === "buildings" && (
        <div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 24, fontSize: 10, width: "100%", marginBottom: 6 }}
            disabled={fire.loading || !gridReady}
            onClick={onComputeExposure}
          >
            Screen Building &amp; Road Exposure
          </button>
          {fire.exposure ? (
            <>
              <div className="kv-row">
                <span className="kv-key">Potentially Exposed</span>
                <span className="kv-value mono">
                  {fire.exposure.exposed_buildings_count} / {fire.exposure.total_buildings_checked} ({fire.exposure.in_fire_zone_buildings_count} in fire)
                </span>
              </div>
              <p className="muted-note" style={{ fontSize: 9 }}>
                Centroid screening only — does NOT predict ignition time, collapse, or safety.
              </p>
              {fire.exposure.buildings.filter((b) => b.exposed).slice(0, 12).map((b) => (
                <button
                  key={b.building_id}
                  type="button"
                  className="traffic-list-item"
                  onClick={() => onSelectBuildingId?.(b.building_id)}
                >
                  <div className="traffic-item-top">
                    <span>{b.name ?? b.building_id}</span>
                    <span className="env-prov-badge simulated">{b.in_fire_zone ? "FIRE ZONE" : b.exposure_category.toUpperCase()}</span>
                  </div>
                  <div className="traffic-item-meta mono">
                    Heat: {b.relative_heat_index.toFixed(1)}/100 · Dist: {b.distance_to_fire_m ?? "—"} m · {b.exposure_duration_s}s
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
            disabled={fire.loading || !gridReady}
            onClick={onComputeExposure}
          >
            Screen Building &amp; Road Exposure
          </button>
          {fire.exposure ? (
            <>
              <div className="kv-row">
                <span className="kv-key">Potentially Exposed</span>
                <span className="kv-value mono">
                  {fire.exposure.exposed_roads_count} / {fire.exposure.total_roads_checked}
                </span>
              </div>
              <p className="muted-note" style={{ fontSize: 9 }}>
                Road-midpoint screening only — does NOT sweep full segments or close roads.
              </p>
              {fire.exposure.roads.filter((r) => r.exposed).slice(0, 12).map((r) => (
                <div key={r.road_id} className="traffic-list-item" style={{ cursor: "default" }}>
                  <div className="traffic-item-top">
                    <span>{r.name ?? r.road_id}</span>
                    <span className="env-prov-badge simulated">{r.exposure_category.toUpperCase()}</span>
                  </div>
                  <div className="traffic-item-meta mono">
                    {r.road_class ?? "road"} · Heat: {r.relative_heat_index.toFixed(1)}/100 · {r.distance_to_fire_m ?? "—"} m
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
          {diag.grid && (
            <>
              <div className="kv-row">
                <span className="kv-key">Grid / Cell</span>
                <span className="kv-value mono">
                  {diag.grid.rows}×{diag.grid.cols} ({diag.grid.cell_height_m}×{diag.grid.cell_width_m} m)
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Eligible / Barrier</span>
                <span className="kv-value mono">
                  {diag.grid.eligible_fuel_cells} / {diag.grid.water_barrier_cells + diag.grid.road_barrier_cells}
                </span>
              </div>
              <div className="kv-row">
                <span className="kv-key">Veg / Urban / NoData</span>
                <span className="kv-value mono">
                  {diag.grid.vegetation_cells} / {diag.grid.urban_assumed_cells} / {diag.grid.nodata_cells}
                </span>
              </div>
            </>
          )}
          {diag.wind && (
            <div className="kv-row">
              <span className="kv-key">Wind Source</span>
              <span className="kv-value">{diag.wind.source_type} ({diag.wind.provenance})</span>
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
          <div className="inspector-source-note" style={{ marginTop: 6 }}>
            <div style={{ fontSize: 10, fontWeight: 600 }}>Limitations</div>
            <ul className="disaster-list">
              {diag.limitations.map((m, i) => (
                <li key={i}>{m}</li>
              ))}
            </ul>
          </div>
        </>
      )}
    </div>
  );
}
