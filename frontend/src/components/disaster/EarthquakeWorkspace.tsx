import { useState } from "react";
import { Activity, Play, RotateCcw, StepForward } from "lucide-react";
import { ScreeningFeedback } from "@/components/disaster/ScreeningFeedback";
import type { UseEarthquakeScreeningResult } from "@/hooks/useEarthquakeScreening";
import type { AttenuationProfile, EarthquakeLayerToggles } from "@/types/earthquake";

type EqTab = "overview" | "configure" | "shaking" | "buildings" | "infrastructure" | "diagnostics" | "provenance";

interface EarthquakeWorkspaceProps {
  earthquake: UseEarthquakeScreeningResult;
  onPrepareGrid: () => void;
  onSelectBuildingId?: (buildingId: string) => void;
}

export function EarthquakeWorkspace({
  earthquake,
  onPrepareGrid,
  onSelectBuildingId,
}: EarthquakeWorkspaceProps) {
  const [tab, setTab] = useState<EqTab>("overview");
  const [mag, setMag] = useState("5.8");
  const [depthKm, setDepthKm] = useState("12");
  const [radiusKm, setRadiusKm] = useState("5");
  const [profile, setProfile] = useState<AttenuationProfile>("standard");
  const [slope, setSlope] = useState("1.5");
  const [siteAmp, setSiteAmp] = useState("1.0");
  const [refPga, setRefPga] = useState("");
  const [epiLat, setEpiLat] = useState("");
  const [epiLon, setEpiLon] = useState("");
  const [gridRes, setGridRes] = useState("200");
  const [timeStep, setTimeStep] = useState("5");
  const [durationS, setDurationS] = useState("60");
  const [seed, setSeed] = useState("42");

  const st = earthquake.state;
  const sh = earthquake.shaking;
  const bldg = earthquake.buildings;
  const infra = earthquake.infrastructure;
  const diag = earthquake.diagnostics;
  const prov = earthquake.provenance;
  const gridReady = Boolean(diag?.grid);

  async function handleApplyConfig() {
    const parsedPga = refPga.trim() ? Number.parseFloat(refPga) : null;
    const parsedLat = epiLat.trim() ? Number.parseFloat(epiLat) : null;
    const parsedLon = epiLon.trim() ? Number.parseFloat(epiLon) : null;
    await earthquake.configure({
      magnitude_mw: Math.max(2, Math.min(9, Number.parseFloat(mag) || 5.8)),
      focal_depth_km: Math.max(1, Math.min(300, Number.parseFloat(depthKm) || 12)),
      analysis_radius_km: Math.max(0.5, Math.min(50, Number.parseFloat(radiusKm) || 5)),
      attenuation_profile: profile,
      attenuation_slope: Math.max(0.5, Math.min(4, Number.parseFloat(slope) || 1.5)),
      site_amplification_factor: Math.max(0.5, Math.min(2.5, Number.parseFloat(siteAmp) || 1)),
      reference_pga_g: parsedPga !== null && Number.isFinite(parsedPga) && parsedPga > 0 ? parsedPga : null,
      epicentre_lat: parsedLat !== null && Number.isFinite(parsedLat) ? parsedLat : null,
      epicentre_lon: parsedLon !== null && Number.isFinite(parsedLon) ? parsedLon : null,
      grid_resolution_m: Math.max(50, Math.min(1000, Number.parseFloat(gridRes) || 200)),
      time_step_s: Math.max(1, Math.min(300, Number.parseFloat(timeStep) || 5)),
      max_duration_s: Math.max(5, Number.parseFloat(durationS) || 60),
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
        Earthquake scenario screening based on configured assumptions and available geographic data. Not a validated seismic hazard forecast or structural safety assessment.
      </div>

      <div className="disaster-lifecycle-bar">
        <button
          type="button"
          className="btn"
          style={{ height: 24, fontSize: 10, padding: "0 6px" }}
          disabled={earthquake.loading}
          onClick={onPrepareGrid}
        >
          <Activity size={11} /> Prepare Grid
        </button>
        <button
          type="button"
          className="btn btn-primary"
          style={{ height: 24, fontSize: 10, padding: "0 6px" }}
          disabled={earthquake.loading || !gridReady}
          onClick={() => void earthquake.run(12)}
        >
          <Play size={11} /> Run
        </button>
        <button
          type="button"
          className="btn"
          style={{ height: 24, padding: "0 5px" }}
          disabled={earthquake.loading || !gridReady}
          onClick={() => void earthquake.step()}
          title="Step earthquake screening"
          aria-label="Step earthquake screening"
        >
          <StepForward size={11} /> Step
        </button>
        <button
          type="button"
          className="btn"
          style={{ height: 24, padding: "0 5px" }}
          disabled={earthquake.loading}
          onClick={() => void earthquake.reset()}
          title="Reset earthquake screening"
          aria-label="Reset earthquake screening"
        >
          <RotateCcw size={11} /> Reset
        </button>
      </div>

      <ScreeningFeedback loading={earthquake.loading} error={earthquake.error} notice={earthquake.notice} />

      <div className="disaster-tabs" style={{ gridTemplateColumns: "repeat(7, 1fr)", marginBottom: 6 }}>
        {(
          [
            ["overview", "Over"],
            ["configure", "Cfg"],
            ["shaking", "Shake"],
            ["buildings", "Bldg"],
            ["infrastructure", "Infra"],
            ["diagnostics", "Diag"],
            ["provenance", "Prov"],
          ] as [EqTab, string][]
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`env-tab ${tab === id ? "active" : ""}`}
            style={{ fontSize: 8.5, padding: "4px 1px" }}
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
            <span className="kv-key">Engine Status</span>
            <span className="kv-value">
              <span className={`disaster-badge status-${st.model_status === "COMPLETED" ? "completed" : "validated"}`}>
                {st.model_status}
              </span>
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Mw / Depth</span>
            <span className="kv-value mono">Mw {st.magnitude_mw} · {st.focal_depth_km} km</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Epicentre</span>
            <span className="kv-value mono" style={{ fontSize: 10 }}>
              {st.epicentre_lat.toFixed(4)}, {st.epicentre_lon.toFixed(4)}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Radius / Sweep</span>
            <span className="kv-value mono">{st.analysis_radius_km} km · {st.wave_sweep_radius_km.toFixed(2)} km</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Sim Time / Steps</span>
            <span className="kv-value mono">{st.sim_time_s}s ({st.step_count} steps)</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Peak Shaking Idx</span>
            <span className="kv-value mono">{st.peak_shaking_index.toFixed(1)} / 100 (rel.)</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Buildings (Exp / Ana)</span>
            <span className="kv-value mono">
              {st.exposed_buildings_count} / {st.total_buildings_checked}{" "}
              {st.buildings_truncated ? (
                <span className="env-prov-badge estimated" title="Partial spatially sampled subset (client-reported eligible)">
                  {(st.buildings_coverage_pct ?? 0).toFixed(1)}% SAMPLE
                </span>
              ) : null}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Ind. / Insuff. / Unk</span>
            <span className="kv-value mono">
              {st.confirmed_indicator_count ?? 0} / {st.insufficient_data_count ?? st.unknown_vulnerability_count} / {st.unknown_vulnerability_only_count ?? 0}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Infra (Exp / Ana)</span>
            <span className="kv-value mono">
              {st.exposed_infrastructure_count} / {st.total_infrastructure_checked}{" "}
              {st.infrastructure_truncated ? (
                <span className="env-prov-badge estimated">PARTIAL</span>
              ) : null}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Geological Data</span>
            <span className="kv-value">
              <span className="env-prov-badge unavailable">{st.geological_data_status}</span>
            </span>
          </div>
        </>
      )}

      {tab === "configure" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Magnitude (Mw)</span>
            <input className="disaster-seed-input" type="number" step="0.1" min={2} max={9} value={mag} onChange={(e) => setMag(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Focal Depth (km)</span>
            <input className="disaster-seed-input" type="number" step="0.5" min={1} max={300} value={depthKm} onChange={(e) => setDepthKm(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Radius (km)</span>
            <input className="disaster-seed-input" type="number" step="0.5" min={0.5} max={50} value={radiusKm} onChange={(e) => setRadiusKm(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Decay Profile</span>
            <select
              aria-label="Earthquake attenuation profile"
              value={profile}
              onChange={(e) => setProfile(e.target.value as AttenuationProfile)}
              className="disaster-select"
              style={{ width: 112, flex: "none" }}
            >
              <option value="standard">standard (1.5)</option>
              <option value="rapid">rapid (2.2)</option>
              <option value="gradual">gradual (1.0)</option>
              <option value="custom">custom</option>
            </select>
          </label>
          {profile === "custom" && (
            <label className="kv-row" style={{ fontSize: 10 }}>
              <span>Custom Slope (k)</span>
              <input className="disaster-seed-input" type="number" step="0.1" min={0.5} max={4} value={slope} onChange={(e) => setSlope(e.target.value)} />
            </label>
          )}
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Site Amp (USER)</span>
            <input className="disaster-seed-input" type="number" step="0.1" min={0.5} max={2.5} value={siteAmp} onChange={(e) => setSiteAmp(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Ref PGA g (opt.)</span>
            <input className="disaster-seed-input" type="number" step="0.01" placeholder="none" value={refPga} onChange={(e) => setRefPga(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Epicentre Lat</span>
            <input className="disaster-seed-input" type="text" placeholder="center" value={epiLat} onChange={(e) => setEpiLat(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Epicentre Lon</span>
            <input className="disaster-seed-input" type="text" placeholder="center" value={epiLon} onChange={(e) => setEpiLon(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Grid Res (m)</span>
            <input className="disaster-seed-input" type="number" min={50} max={1000} value={gridRes} onChange={(e) => setGridRes(e.target.value)} />
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>dt (s) / Dur (s)</span>
            <span style={{ display: "flex", gap: 3 }}>
              <input className="disaster-seed-input" style={{ width: 42 }} type="number" min={1} value={timeStep} onChange={(e) => setTimeStep(e.target.value)} />
              <input className="disaster-seed-input" style={{ width: 46 }} type="number" min={5} value={durationS} onChange={(e) => setDurationS(e.target.value)} />
            </span>
          </label>
          <label className="kv-row" style={{ fontSize: 10 }}>
            <span>Seed</span>
            <input className="disaster-seed-input" type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} />
          </label>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 24, fontSize: 10.5, marginTop: 4 }}
            disabled={earthquake.loading}
            onClick={() => void handleApplyConfig()}
          >
            Apply Earthquake Config
          </button>
        </div>
      )}

      {tab === "shaking" && (
        <div>
          <p className="muted-note" style={{ fontSize: 9.5, marginBottom: 6 }}>
            Configurable relative distance-decay index (0–100) — NOT a validated GMPE, MMI, PGA, or spectral acceleration.
          </p>
          {sh && (
            <>
              <div className="kv-row">
                <span className="kv-key">Peak / Exposed</span>
                <span className="kv-value mono">{sh.peak_index.toFixed(1)} / {sh.exposed_cells} cells</span>
              </div>
              <div className="env-marker-legend" style={{ marginTop: 6, marginBottom: 6 }}>
                <div style={{ fontWeight: 600, fontSize: 9.5, marginBottom: 2 }}>Relative Shaking Index (0–100)</div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {sh.legend.map((l) => (
                    <span key={l.category} style={{ fontSize: 9 }}>
                      <i className="env-dot" style={{ background: l.color, borderRadius: 1 }} />
                      {l.label} {l.max_index !== null ? `${l.min_index}–${l.max_index}` : `>=${l.min_index}`}
                    </span>
                  ))}
                </div>
              </div>
            </>
          )}
          <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 10.5 }}>
            {(
              [
                ["epicentre", "Epicentre Marker"],
                ["rings", "Concentric Distance Rings"],
                ["heatmap", "Relative Shaking Heatmap"],
                ["sweepWave", "Illustrative Sweep Ring"],
                ["buildings", "Building Exposure Markers"],
                ["infrastructure", "Infrastructure Markers"],
              ] as [keyof EarthquakeLayerToggles, string][]
            ).map(([k, lbl]) => (
              <label key={k} style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={earthquake.toggles[k]}
                  onChange={(e) => earthquake.setToggle(k, e.target.checked)}
                />
                {lbl}
              </label>
            ))}
          </div>
        </div>
      )}

      {tab === "buildings" && bldg && (
        <div>
          {bldg.coverage?.truncated && (
            <div className="disaster-badge status-paused" role="note" style={{ display: "block", marginBottom: 6, fontSize: 9 }}>
              PARTIAL SAMPLE: {bldg.coverage.server_analyzed_count ?? bldg.coverage.analyzed} of {bldg.coverage.eligible_in_radius} client-reported eligible buildings analyzed ({bldg.coverage.coverage_pct.toFixed(1)}%, omitted {bldg.coverage.omitted}). Not a complete city inventory.
            </div>
          )}
          <div className="kv-row">
            <span className="kv-key">Client Loaded / Elig</span>
            <span className="kv-value mono">
              {bldg.coverage
                ? `${bldg.coverage.client_reported_loaded ?? bldg.coverage.loaded} / ${bldg.coverage.client_reported_eligible_in_radius ?? bldg.coverage.eligible_in_radius}`
                : bldg.total_checked}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Submitted / Srv Uniq</span>
            <span className="kv-value mono">
              {bldg.coverage
                ? `${bldg.coverage.submitted_count ?? bldg.coverage.submitted} / ${bldg.coverage.server_unique_count ?? bldg.server_unique_count ?? bldg.total_checked}`
                : bldg.total_checked}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Analyzed / Omitted</span>
            <span className="kv-value mono">
              {bldg.coverage?.server_analyzed_count ?? bldg.total_checked} / {bldg.coverage?.omitted ?? 0} ({(bldg.coverage?.coverage_pct ?? 100).toFixed(1)}%)
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Srv Outside / Unana</span>
            <span className="kv-value mono">
              {bldg.coverage?.server_outside_radius_count ?? bldg.server_outside_radius_count ?? 0} / {bldg.coverage?.server_unanalyzed_count ?? bldg.server_unanalyzed_count ?? 0}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Exposed (Idx &ge; 15)</span>
            <span className="kv-value mono">{bldg.exposed_count}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Confirmed Indicators</span>
            <span className="kv-value mono">{bldg.confirmed_indicator_count ?? 0}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Insufficient Data</span>
            <span className="kv-value mono">{bldg.insufficient_data_count ?? bldg.unknown_or_insufficient_count}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Unknown (Partial Tags)</span>
            <span className="kv-value mono">{bldg.unknown_count ?? 0}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Srv Dup / Miss ID</span>
            <span className="kv-value mono">
              {bldg.server_duplicates_removed ?? bldg.duplicates_removed ?? 0} / {bldg.server_missing_ids_count ?? bldg.missing_ids_count ?? 0}
            </span>
          </div>
          {(bldg.client_reported_duplicates_removed ?? bldg.coverage?.client_reported_duplicates_removed) !== undefined &&
          (bldg.client_reported_duplicates_removed ?? bldg.coverage?.client_reported_duplicates_removed) !== null ? (
            <div className="kv-row">
              <span className="kv-key">Client Dup (unverif.)</span>
              <span className="kv-value mono">
                {bldg.client_reported_duplicates_removed ?? bldg.coverage?.client_reported_duplicates_removed}
              </span>
            </div>
          ) : null}
          <p className="muted-note" style={{ fontSize: 9, margin: "4px 0" }}>
            {bldg.trust_boundary_note ?? "Client-reported totals describe frontend preprocessing and are not independently verified by the backend."}
          </p>
          <p className="muted-note" style={{ fontSize: 9, margin: "4px 0" }}>
            {bldg.limitation}
          </p>
          {bldg.items.slice(0, 12).map((b) => (
            <button
              key={b.building_id}
              type="button"
              className="traffic-list-item"
              onClick={() => onSelectBuildingId?.(b.building_id)}
            >
              <div className="traffic-item-top">
                <span>{b.name ?? b.building_id}</span>
                <span className="env-prov-badge unavailable">{b.vulnerability_indicator}</span>
              </div>
              <div className="traffic-item-meta mono">
                Idx: {b.shaking_index.toFixed(1)} · Dist: {b.epicentral_distance_km} km · Mat: {b.material_tag ?? "N/A"}
              </div>
            </button>
          ))}
        </div>
      )}

      {tab === "infrastructure" && infra && (
        <div>
          {infra.truncated && (
            <div className="disaster-badge status-paused" role="note" style={{ display: "block", marginBottom: 6, fontSize: 9 }}>
              PARTIAL INVENTORY: One or more infrastructure layers were spatially sampled within configured per-layer limits.
            </div>
          )}
          <div className="kv-row">
            <span className="kv-key">Exposed / Analyzed</span>
            <span className="kv-value mono">{infra.exposed_count} / {infra.total_checked}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Srv Dup / Miss ID</span>
            <span className="kv-value mono">
              {infra.server_duplicates_removed ?? infra.duplicates_removed ?? 0} / {infra.server_missing_ids_count ?? infra.missing_ids_count ?? 0}
            </span>
          </div>
          {infra.client_reported_duplicates_removed !== undefined && infra.client_reported_duplicates_removed !== null ? (
            <div className="kv-row">
              <span className="kv-key">Client Dup (unverif.)</span>
              <span className="kv-value mono">{infra.client_reported_duplicates_removed}</span>
            </div>
          ) : null}
          <p className="muted-note" style={{ fontSize: 9, margin: "4px 0" }}>
            {infra.trust_boundary_note ?? "Client-reported totals describe frontend preprocessing and are not independently verified by the backend."}
          </p>
          <p className="muted-note" style={{ fontSize: 9, margin: "4px 0" }}>
            {infra.limitation}
          </p>
          {infra.layer_coverage && Object.keys(infra.layer_coverage).length > 0
            ? Object.entries(infra.layer_coverage).map(([layer, cov]) => (
                <div key={layer} className="kv-row">
                  <span className="kv-key">{layer}</span>
                  <span className="kv-value mono" style={{ fontSize: 9.5 }}>
                    {cov.server_analyzed_count ?? cov.analyzed}/{cov.eligible_in_radius} ({cov.coverage_pct.toFixed(1)}% · c:{cov.client_reported_loaded ?? cov.loaded} · s:{cov.submitted_count ?? cov.submitted} · u:{cov.server_unique_count ?? cov.server_analyzed_count ?? cov.analyzed}{cov.truncated ? `, -${cov.omitted}` : ""})
                  </span>
                </div>
              ))
            : Object.entries(infra.by_layer).map(([layer, count]) => (
                <div key={layer} className="kv-row">
                  <span className="kv-key">{layer}</span>
                  <span className="kv-value mono">{count}</span>
                </div>
              ))}
          {infra.items.slice(0, 10).map((it) => (
            <div key={`${it.layer}:${it.infra_id}`} className="traffic-list-item" style={{ cursor: "default" }}>
              <div className="traffic-item-top">
                <span>{it.name ?? it.infra_id}</span>
                <span className="env-prov-badge estimated">{it.layer.toUpperCase()}</span>
              </div>
              <div className="traffic-item-meta mono">
                Idx: {it.shaking_index.toFixed(1)} · Dist: {it.epicentral_distance_km} km
              </div>
            </div>
          ))}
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
          <div className="kv-row">
            <span className="kv-key">Geological Data</span>
            <span className="kv-value"><span className="env-prov-badge unavailable">{diag.geological_data_status}</span></span>
          </div>
          {diag.grid && (
            <div className="kv-row">
              <span className="kv-key">Grid / Inside R</span>
              <span className="kv-value mono">
                {diag.grid.rows}×{diag.grid.cols} ({diag.grid.cells_within_radius} cells)
              </span>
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

      {tab === "provenance" && prov && (
        <div className="traffic-list">
          {prov.entries.map((e, i) => (
            <div key={i} className="traffic-list-item" style={{ cursor: "default" }}>
              <div className="traffic-item-top">
                <span>{e.field}</span>
                <span className={`env-prov-badge ${e.provenance.toLowerCase()}`}>{e.provenance}</span>
              </div>
              <div className="traffic-item-meta">{e.source}</div>
              <div className="traffic-item-meta">{e.note}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
