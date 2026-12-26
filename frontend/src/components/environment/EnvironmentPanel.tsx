import { useState } from "react";
import { Activity, CloudSun, RefreshCw, X } from "lucide-react";
import type { UseEnvironmentDataResult } from "@/hooks/useEnvironmentData";
import type { ProvenanceType } from "@/types/environment";

type EnvTab = "overview" | "aq" | "weather" | "heat" | "noise" | "sources";

interface EnvironmentPanelProps {
  environment: UseEnvironmentDataResult;
  locationName?: string | null;
  onClose: () => void;
  onOpenAnalytics: () => void;
  onFocusCoords?: (lat: number, lon: number) => void;
}

function ProvBadge({ provenance }: { provenance: ProvenanceType }) {
  const label = provenance === "source_reported" ? "SOURCE-REPORTED" : provenance.toUpperCase();
  return <span className={`env-prov-badge ${provenance}`}>{label}</span>;
}

export function EnvironmentPanel({
  environment,
  locationName,
  onClose,
  onOpenAnalytics,
  onFocusCoords,
}: EnvironmentPanelProps) {
  const [tab, setTab] = useState<EnvTab>("overview");
  const data = environment.analytics;
  const aq = data?.air_quality;
  const weather = data?.weather;
  const temp = data?.temperature;
  const noise = data?.noise;

  const findObs = (list: typeof aq extends undefined ? never : NonNullable<typeof aq>["pollutants"], param: string) =>
    list?.find((o) => o.parameter === param);

  const curTemp = weather?.current.find((o) => o.parameter === "temperature_2m");
  const curHum = weather?.current.find((o) => o.parameter === "relative_humidity_2m");
  const curRain = weather?.current.find((o) => o.parameter === "precipitation");
  const curWind = weather?.current.find((o) => o.parameter === "wind_speed_10m");
  const selectedStation = aq?.stations.find((s) => s.id === environment.selectedStationId) ?? null;

  return (
    <aside className="env-panel" aria-label="Environmental intelligence panel">
      <div className="layer-manager-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <CloudSun size={13} color="var(--accent)" />
          <span>Environment</span>
          <span className="env-prov-badge estimated">MODEL + LIVE</span>
        </div>
        <button
          type="button"
          className="btn btn-ghost"
          style={{ height: 20, padding: "0 4px" }}
          onClick={onClose}
          aria-label="Close environment panel"
        >
          <X size={13} />
        </button>
      </div>

      <div className="env-controls-box">
        <div style={{ display: "flex", gap: 4, marginBottom: 6 }}>
          <button
            type="button"
            className="btn btn-primary"
            style={{ height: 26, fontSize: 11, flex: 1 }}
            disabled={environment.loading}
            onClick={() => void environment.refresh()}
          >
            <RefreshCw size={11} className={environment.loading ? "spin" : undefined} />
            {environment.loading ? "Loading…" : data ? "Refresh Data" : `Load${locationName ? ` (${locationName})` : ""}`}
          </button>
          <button
            type="button"
            className="btn"
            style={{ height: 26, fontSize: 11 }}
            onClick={onOpenAnalytics}
          >
            <Activity size={11} /> Charts
          </button>
        </div>

        <div className="env-toggles-grid">
          <label>
            <input
              type="checkbox"
              checked={environment.layerToggles.stations}
              onChange={(e) => environment.setLayerToggle("stations", e.target.checked)}
            />
            Model Grid
          </label>
          <label>
            <input
              type="checkbox"
              checked={environment.layerToggles.heatGrid}
              onChange={(e) => environment.setLayerToggle("heatGrid", e.target.checked)}
            />
            Heat Grid (Est.)
          </label>
          <label>
            <input
              type="checkbox"
              checked={environment.layerToggles.windVectors}
              onChange={(e) => environment.setLayerToggle("windVectors", e.target.checked)}
            />
            Wind
          </label>
          <label>
            <input
              type="checkbox"
              checked={environment.layerToggles.rainfall}
              onChange={(e) => environment.setLayerToggle("rainfall", e.target.checked)}
            />
            Rainfall
          </label>
        </div>

        {environment.error && (
          <div className="traffic-error" role="alert">
            {environment.error}
          </div>
        )}
      </div>

      <div className="env-tabs">
        {(
          [
            ["overview", "Over"],
            ["aq", "AQ"],
            ["weather", "Weather"],
            ["heat", "Heat"],
            ["noise", "Noise"],
            ["sources", "Src"],
          ] as [EnvTab, string][]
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

      <div className="env-body">
        {!data && !environment.loading && (
          <p className="muted-note" style={{ margin: "4px 0" }}>
            Click <strong>Load</strong> to retrieve live Open-Meteo weather, CAMS air quality, and 3×3 heat grid data for {locationName ?? "this location"}.
          </p>
        )}

        {data && tab === "overview" && (
          <>
            <div className="kv-row">
              <span className="kv-key">US AQI (CAMS)</span>
              <span className="kv-value">
                {aq?.us_aqi ?? "N/A"}
                {aq?.us_aqi_category ? ` · ${aq.us_aqi_category}` : ""}{" "}
                <ProvBadge provenance={aq?.provenance ?? "unavailable"} />
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">PM2.5</span>
              <span className="kv-value">
                {findObs(aq!.pollutants, "pm2_5")?.value ?? "N/A"} µg/m³
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Air Temp (2m)</span>
              <span className="kv-value">
                {curTemp?.value ?? "N/A"} °C <ProvBadge provenance={weather?.provenance ?? "unavailable"} />
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Humidity</span>
              <span className="kv-value">{curHum?.value ?? "N/A"} %</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Precipitation</span>
              <span className="kv-value">{curRain?.value ?? "N/A"} mm</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Wind Speed</span>
              <span className="kv-value">{curWind?.value ?? "N/A"} km/h</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Noise (dB)</span>
              <span className="kv-value">
                UNAVAILABLE <ProvBadge provenance="unavailable" />
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Physical Stations</span>
              <span className="kv-value">{data.physical_station_count ?? 0}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Model Grid Points</span>
              <span className="kv-value">{data.model_grid_count ?? data.station_count}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Freshness</span>
              <span className="kv-value" style={{ textTransform: "uppercase" }}>
                {weather?.freshness ?? "—"} {weather?.cached ? "(cache)" : "(live)"}
              </span>
            </div>
            <div className="env-marker-legend">
              <span><i className="env-dot model" /> Model grid (ESTIMATED)</span>
              <span><i className="env-dot station" /> Physical station (OpenAQ key)</span>
              <span><i className="env-dot heat" /> 3×3 heat grid (ESTIMATED)</span>
            </div>
            {aq?.observation_time && (
              <p className="muted-note" style={{ fontSize: 9.5, marginTop: 6 }}>
                Model obs: {aq.observation_time} · Retrieved: {aq.retrieved_at}. Open-Meteo / CAMS values are ESTIMATED model outputs (not physical ground sensors).
              </p>
            )}
          </>
        )}

        {data && tab === "aq" && (
          <>
            {aq?.available ? (
              <>
                <div className="kv-row">
                  <span className="kv-key">US AQI (EPA scale)</span>
                  <span className="kv-value">
                    {aq.us_aqi ?? "—"}
                    {aq.us_aqi_category ? ` (${aq.us_aqi_category})` : ""}{" "}
                    <ProvBadge provenance={aq.provenance} />
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">European AQI (EEA)</span>
                  <span className="kv-value">{aq.european_aqi ?? "—"} (separate scale)</span>
                </div>
                {aq.pollutants.map((p) => (
                  <div key={p.parameter} className="kv-row">
                    <span className="kv-key">{p.label}</span>
                    <span className="kv-value">
                      {p.value !== null ? `${p.value} ${p.unit}` : "Unavailable"}
                    </span>
                  </div>
                ))}
                <div className="inspector-source-note" style={{ marginTop: 6 }}>
                  <div style={{ fontSize: 10.5, fontWeight: 600, marginBottom: 4 }}>
                    Model Grid &amp; Stations ({aq.stations.length})
                  </div>
                  {aq.stations.map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      className={`traffic-list-item ${environment.selectedStationId === s.id ? "active" : ""}`}
                      onClick={() => {
                        environment.setSelectedStationId(s.id);
                        onFocusCoords?.(s.lat, s.lon);
                      }}
                    >
                      <div className="traffic-item-top">
                        <span>{s.name}</span>
                        <ProvBadge provenance={s.provenance} />
                      </div>
                      <div className="traffic-item-meta mono">
                        {s.station_type === "air_quality_model" ? "MODEL GRID" : "STATION"} · {s.lat.toFixed(3)}, {s.lon.toFixed(3)} · PM2.5 {s.primary_value ?? "N/A"} {s.primary_unit ?? ""}
                      </div>
                      <div className="traffic-item-meta">
                        Quality: {s.quality_status ?? "modelled"} · Calibration: {s.calibration_status ?? "not_applicable_model"}
                      </div>
                    </button>
                  ))}
                  {selectedStation && (
                    <p className="muted-note" style={{ fontSize: 9.5, marginTop: 4 }}>
                      {selectedStation.provider} · Obs: {selectedStation.observation_time ?? "—"} · Retrieved: {selectedStation.retrieved_at ?? aq.retrieved_at}
                    </p>
                  )}
                </div>
                <p className="muted-note" style={{ fontSize: 9.5, marginTop: 6 }}>
                  {aq.aqi_standard_note}
                </p>
              </>
            ) : (
              <p className="muted-note">{aq?.error ?? "Air quality UNAVAILABLE."}</p>
            )}
          </>
        )}

        {data && tab === "weather" && (
          <>
            {weather?.available ? (
              <>
                {weather.current.map((o) => (
                  <div key={o.parameter} className="kv-row">
                    <span className="kv-key">{o.label}</span>
                    <span className="kv-value">
                      {o.value !== null ? `${o.value} ${o.unit}` : "Unavailable"}
                    </span>
                  </div>
                ))}
                <div className="kv-row">
                  <span className="kv-key">Obs. Time</span>
                  <span className="kv-value mono">{weather.observation_time ?? "—"}</span>
                </div>
                <div className="inspector-source-note" style={{ marginTop: 6 }}>
                  <div style={{ fontSize: 10.5, fontWeight: 600, marginBottom: 4 }}>
                    Next Forecast Points
                  </div>
                  {weather.hourly
                    .filter((h) => h.is_forecast)
                    .slice(0, 6)
                    .map((h) => (
                      <div key={h.timestamp} className="kv-row">
                        <span className="kv-key mono">{h.timestamp.slice(5, 16)} (fcst)</span>
                        <span className="kv-value">
                          {h.temperature_2m_c ?? "—"}°C · {h.precipitation_mm ?? 0}mm
                        </span>
                      </div>
                    ))}
                </div>
              </>
            ) : (
              <p className="muted-note">{weather?.error ?? "Weather UNAVAILABLE."}</p>
            )}
          </>
        )}

        {data && tab === "heat" && (
          <>
            {temp?.available ? (
              <>
                <div className="kv-row">
                  <span className="kv-key">Air temperature (2 m)</span>
                  <span className="kv-value">
                    {temp.air_temperature_c?.value ?? "N/A"} °C <ProvBadge provenance={temp.provenance} />
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Soil temperature (0 cm)</span>
                  <span className="kv-value">
                    {temp.surface_temperature_c?.value ?? "N/A"} °C
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Satellite LST</span>
                  <span className="kv-value">
                    UNAVAILABLE <ProvBadge provenance="unavailable" />
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Grid Range</span>
                  <span className="kv-value">
                    {temp.min_air_temp_c ?? "—"}–{temp.max_air_temp_c ?? "—"} °C
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Resolution</span>
                  <span className="kv-value">~{temp.grid_resolution_km ?? "—"} km (3×3)</span>
                </div>
                <div className="env-heat-legend">
                  <span className="env-swatch" style={{ background: "#2563eb" }} /> ≤5°
                  <span className="env-swatch" style={{ background: "#0891b2" }} /> 15°
                  <span className="env-swatch" style={{ background: "#16a34a" }} /> 22°
                  <span className="env-swatch" style={{ background: "#eab308" }} /> 28°
                  <span className="env-swatch" style={{ background: "#f97316" }} /> 34°
                  <span className="env-swatch" style={{ background: "#dc2626" }} /> 35°+
                </div>
                <p className="muted-note" style={{ fontSize: 9.5, marginTop: 6 }}>
                  {temp.note}
                </p>
              </>
            ) : (
              <p className="muted-note">{temp?.error ?? "Temperature grid UNAVAILABLE."}</p>
            )}
          </>
        )}

        {data && tab === "noise" && (
          <div>
            <div className="kv-row">
              <span className="kv-key">Calibrated dB</span>
              <span className="kv-value">
                UNAVAILABLE <ProvBadge provenance={noise?.provenance ?? "unavailable"} />
              </span>
            </div>
            <p className="muted-note" style={{ marginTop: 6 }}>
              {noise?.note}
            </p>
          </div>
        )}

        {tab === "sources" && (
          <div className="traffic-list">
            {(environment.status?.providers ?? []).map((p) => (
              <div key={p.id} className="traffic-list-item" style={{ cursor: "default" }}>
                <div className="traffic-item-top">
                  <span>{p.name}</span>
                  <ProvBadge provenance={p.status === "available" ? p.default_provenance : "unavailable"} />
                </div>
                <div className="traffic-item-meta">
                  Status: {p.status} · Key required: {p.key_required ? "Yes (optional)" : "No"}
                </div>
                <div className="traffic-item-meta">{p.coverage_note}</div>
                <div className="traffic-item-meta">{p.license_note}</div>
                {p.rate_limit_note && (
                  <div className="traffic-item-meta">Limits: {p.rate_limit_note}</div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="env-attribution-bar">
        Data: Open-Meteo.com (CC BY 4.0) · Free tier: non-commercial use only
      </div>
    </aside>
  );
}
