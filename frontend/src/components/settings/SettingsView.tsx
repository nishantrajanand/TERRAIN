import { Layers, PlugZap, RefreshCw, ShieldCheck } from "lucide-react";
import { StatusBadge } from "@/components/common/StatusBadge";
import { getCity3DProviders } from "@/geography/cityProviders";
import { getGeographySourceConfig } from "@/geography/config";
import {
  COVERAGE_STATUS_LABELS,
  DEFAULT_RENDERING_SETTINGS,
  QUALITY_PRESETS,
  type ImageryStyle,
  type LiveRenderingTelemetry,
  type ProviderPreference,
  type QualityProfile,
  type RenderingSettings,
  type RoadDetailLevel,
  type ShadowQuality,
} from "@/geography/renderingSettings";
import type { OllamaStatusState } from "@/hooks/useOllamaStatus";
import type { SystemStatusState } from "@/hooks/useSystemStatus";
import { API_BASE_URL } from "@/services/apiClient";

interface SettingsViewProps {
  system: SystemStatusState;
  ollama: OllamaStatusState;
  renderingSettings?: RenderingSettings;
  liveTelemetry?: LiveRenderingTelemetry | null;
  onUpdateRenderingSettings?: (patch: Partial<RenderingSettings>) => void;
}

function formatBytes(bytes: number | null): string {
  if (!bytes || bytes <= 0) return "—";
  const gb = bytes / (1024 * 1024 * 1024);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  return `${(bytes / (1024 * 1024)).toFixed(0)} MB`;
}

export function SettingsView({
  system,
  ollama,
  renderingSettings = DEFAULT_RENDERING_SETTINGS,
  liveTelemetry = null,
  onUpdateRenderingSettings,
}: SettingsViewProps) {
  const geo = getGeographySourceConfig();
  const providerConfig = getCity3DProviders(renderingSettings.preferredProvider);
  const activeProviderMeta = providerConfig.providers.find(
    (p) => p.id === (liveTelemetry?.activeProviderId ?? providerConfig.selected),
  );
  const aiStatus = ollama.status;

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">Settings & Local AI Configuration</h1>
          <p className="page-subtitle">
            Manage diagnostics for backend connectivity, local Ollama inference, database health, and geography sources.
          </p>
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => {
            void system.refresh();
            void ollama.refresh();
          }}
          disabled={system.loading || ollama.loading}
        >
          <RefreshCw size={13} />
          Refresh All
        </button>
      </div>

      {/* Local AI (Ollama) section */}
      <div className="card" style={{ marginBottom: 12, display: "flex", gap: 10, alignItems: "center" }} aria-label="About">
        <img src="/terrain-logo.svg" width={32} height={32} alt="" />
        <div>
          <strong>TERRAIN</strong>
          <div className="muted-note">Intelligent Planetary Systems</div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 12 }}>
        <div className="card-header">
          <h2 className="card-title">Local AI — Ollama Connection Manager</h2>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <StatusBadge status={aiStatus?.status ?? "unavailable"} />
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void ollama.runTest()}
              disabled={ollama.testing || !system.backendReachable}
            >
              <PlugZap size={13} />
              {ollama.testing ? "Testing..." : "Test Connection"}
            </button>
          </div>
        </div>

        <div className="grid-2">
          <div>
            <div className="kv-row">
              <span className="kv-key">Ollama Status</span>
              <span className="kv-value">
                {aiStatus
                  ? aiStatus.reachable
                    ? `reachable (${aiStatus.ollama_version ?? "unknown version"})`
                    : "unreachable"
                  : "backend offline"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Base URL</span>
              <span className="kv-value">{aiStatus?.base_url ?? "http://localhost:11434"}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Selected Model</span>
              <span className="kv-value">{aiStatus?.selected_model ?? "qwen3:8b"}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Primary Model Available</span>
              <span className="kv-value">
                {aiStatus ? (aiStatus.model_available ? "yes" : "missing") : "—"}
              </span>
            </div>
          </div>

          <div>
            <div className="kv-row">
              <span className="kv-key">Lightweight Fallback</span>
              <span className="kv-value">
                {aiStatus
                  ? `${aiStatus.policy.fallback_model} (${aiStatus.fallback_model_available ? "installed" : "missing"})`
                  : "qwen3:4b"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Embedding Model</span>
              <span className="kv-value">
                {aiStatus
                  ? `${aiStatus.policy.embedding_model} (${aiStatus.embedding_model_available ? "installed" : "missing"})`
                  : "nomic-embed-text"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Context Window</span>
              <span className="kv-value">
                {aiStatus ? `${aiStatus.policy.context_length} tokens` : "4096 tokens"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Max Loaded LLMs</span>
              <span className="kv-value">{aiStatus?.policy.max_loaded_llms ?? 1}</span>
            </div>
          </div>
        </div>

        <p className="muted-note">
          {aiStatus?.message ?? ollama.error ?? "Checking Ollama status via backend..."}
        </p>

        {ollama.lastTest && (
          <div
            className="code-block"
            style={{
              borderColor: ollama.lastTest.ok
                ? "var(--status-ok-border)"
                : "var(--status-warn-border)",
            }}
          >
            {`Test result [${ollama.lastTest.status}] — model=${ollama.lastTest.checked_model} reachable=${ollama.lastTest.reachable} available=${ollama.lastTest.model_available}${ollama.lastTest.latency_ms !== null ? ` latency=${ollama.lastTest.latency_ms}ms` : ""}\n${ollama.lastTest.message}`}
          </div>
        )}

        {aiStatus && aiStatus.installed_models.length > 0 && (
          <table className="data-table">
            <thead>
              <tr>
                <th>Installed Model</th>
                <th>Parameters</th>
                <th>Quantization</th>
                <th>Size</th>
              </tr>
            </thead>
            <tbody>
              {aiStatus.installed_models.map((m) => (
                <tr key={m.name}>
                  <td className="mono">{m.name}</td>
                  <td>{m.parameter_size ?? "—"}</td>
                  <td>{m.quantization_level ?? "—"}</td>
                  <td className="mono">{formatBytes(m.size_bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {aiStatus && aiStatus.reachable && !aiStatus.model_available && (
          <div className="code-block">
            {`# TERRAIN never downloads models automatically. Install manually when ready:\nollama pull ${aiStatus.selected_model}`}
          </div>
        )}
      </div>

      {/* Security / Permissions */}
      <div className="grid-2" style={{ marginBottom: 12 }}>
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">AI Permission Boundaries</h2>
            <ShieldCheck size={14} color="var(--accent)" />
          </div>
          <p style={{ fontSize: 11, color: "var(--text-muted)", margin: "0 0 8px" }}>
            These flags apply to the basic chat route. The assistant separately runs a fixed list of
            TERRAIN data and map tools; camera moves and city changes wait for your confirmation.
          </p>
          {aiStatus ? (
            Object.entries(aiStatus.permissions).map(([capability, allowed]) => (
              <div className="kv-row" key={capability}>
                <span className="kv-key mono">{capability}</span>
                <span
                  className="kv-value"
                  style={{ color: allowed ? "var(--status-ok)" : "var(--status-err)" }}
                >
                  {allowed ? "allowed" : "denied"}
                </span>
              </div>
            ))
          ) : (
            <p className="muted-note">
              Default-deny policy enforced on backend: LLM cannot access database, filesystem, or shell.
            </p>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Backend & Database</h2>
            <StatusBadge status={system.health?.database.status ?? "unavailable"} />
          </div>
          <div className="kv-row">
            <span className="kv-key">API Base URL</span>
            <span className="kv-value">{API_BASE_URL}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">DB Target</span>
            <span className="kv-value">{system.health?.database.target ?? "not configured"}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">PostGIS</span>
            <span className="kv-value">
              {system.health?.database.postgis_available
                ? system.health.database.postgis_version ?? "enabled"
                : "not detected"}
            </span>
          </div>
          <p className="muted-note">
            {system.health?.database.message ?? system.error ?? "Backend unreachable."}
          </p>
        </div>
      </div>

      {/* 3D City Engine & Rendering Quality */}
      <div className="card" style={{ marginBottom: 12 }}>
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Layers size={14} color="var(--accent)" />
            <h2 className="card-title">3D City Engine &amp; Rendering Quality</h2>
          </div>
          <StatusBadge
            status={
              liveTelemetry?.providerStatus === "active"
                ? "ok"
                : liveTelemetry?.providerStatus === "error" ||
                    liveTelemetry?.providerStatus === "quota_exceeded"
                  ? "unavailable"
                  : "degraded"
            }
            label={
              liveTelemetry?.providerStatus === "active"
                ? "Active"
                : liveTelemetry?.providerStatus === "quota_exceeded"
                  ? "Quota Limit"
                  : "OSM Fallback"
            }
          />
        </div>

        <div className="grid-2">
          <div>
            <div className="kv-row">
              <span className="kv-key">Preferred 3D Provider</span>
              <select
                aria-label="Preferred 3D provider"
                value={renderingSettings.preferredProvider}
                onChange={(e) =>
                  onUpdateRenderingSettings?.({
                    preferredProvider: e.target.value as ProviderPreference,
                  })
                }
                style={{
                  fontSize: 11,
                  padding: "2px 6px",
                  border: "1px solid var(--border-strong)",
                  borderRadius: "var(--radius-sm)",
                  background: "var(--bg-input)",
                  color: "var(--text-primary)",
                }}
              >
                <option value="auto">Auto (Best Available)</option>
                {providerConfig.providers.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label} {p.available ? "(ready)" : "(unconfigured)"}
                  </option>
                ))}
              </select>
            </div>
            <div className="kv-row">
              <span className="kv-key">Base Imagery</span>
              <div style={{ display: "flex", gap: 4 }}>
                {(["satellite", "osm"] as ImageryStyle[]).map((st) => (
                  <button
                    key={st}
                    type="button"
                    className={`filter-chip ${renderingSettings.imageryStyle === st ? "active" : ""}`}
                    onClick={() => onUpdateRenderingSettings?.({ imageryStyle: st })}
                  >
                    {st === "satellite" ? "Satellite (Esri)" : "Street (OSM)"}
                  </button>
                ))}
              </div>
            </div>
            <div className="kv-row">
              <span className="kv-key">Global 3D Terrain</span>
              <button
                type="button"
                className={`filter-chip ${renderingSettings.terrainEnabled ? "active" : ""}`}
                onClick={() =>
                  onUpdateRenderingSettings?.({
                    terrainEnabled: !renderingSettings.terrainEnabled,
                  })
                }
              >
                {renderingSettings.terrainEnabled ? "AWS Terrarium DEM" : "Flat Ellipsoid"}
              </button>
            </div>
            <div className="kv-row">
              <span className="kv-key">Quality Profile</span>
              <div style={{ display: "flex", gap: 4 }}>
                {(["quality", "balanced", "performance"] as QualityProfile[]).map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    className={`filter-chip ${renderingSettings.qualityProfile === mode ? "active" : ""}`}
                    onClick={() => {
                      const p = QUALITY_PRESETS[mode];
                      onUpdateRenderingSettings?.({
                        qualityProfile: mode,
                        shadowQuality: p.shadowQuality,
                        maximumScreenSpaceError: p.maximumScreenSpaceError,
                        proceduralFacadeDetail: p.proceduralFacadeDetail,
                      });
                    }}
                  >
                    {QUALITY_PRESETS[mode].label}
                  </button>
                ))}
              </div>
            </div>
            <div className="kv-row">
              <span className="kv-key">Shadow Quality</span>
              <div style={{ display: "flex", gap: 4 }}>
                {(["soft", "hard", "off"] as ShadowQuality[]).map((sq) => (
                  <button
                    key={sq}
                    type="button"
                    className={`filter-chip ${renderingSettings.shadowQuality === sq ? "active" : ""}`}
                    onClick={() => onUpdateRenderingSettings?.({ shadowQuality: sq })}
                  >
                    {sq}
                  </button>
                ))}
              </div>
            </div>
            <div className="kv-row">
              <span className="kv-key">
                Max Screen-Space Error ({renderingSettings.maximumScreenSpaceError})
              </span>
              <input
                aria-label="Maximum screen-space error"
                type="range"
                min={4}
                max={32}
                step={2}
                value={renderingSettings.maximumScreenSpaceError}
                onChange={(e) =>
                  onUpdateRenderingSettings?.({
                    maximumScreenSpaceError: Number(e.target.value),
                  })
                }
                style={{ width: 120 }}
              />
            </div>
            <div className="kv-row">
              <span className="kv-key">Procedural Facade Detail</span>
              <button
                type="button"
                aria-label="Toggle procedural facade detail"
                className={`filter-chip ${renderingSettings.proceduralFacadeDetail ? "active" : ""}`}
                onClick={() =>
                  onUpdateRenderingSettings?.({
                    proceduralFacadeDetail: !renderingSettings.proceduralFacadeDetail,
                  })
                }
              >
                {renderingSettings.proceduralFacadeDetail ? "On (procedural)" : "Off (matte)"}
              </button>
            </div>
            <div className="kv-row">
              <span className="kv-key">Road Detail</span>
              <div style={{ display: "flex", gap: 4 }}>
                {(["minimal", "standard", "high"] as RoadDetailLevel[]).map((lvl) => (
                  <button
                    key={lvl}
                    type="button"
                    className={`filter-chip ${(renderingSettings.roadDetailLevel ?? "standard") === lvl ? "active" : ""}`}
                    onClick={() => onUpdateRenderingSettings?.({ roadDetailLevel: lvl })}
                  >
                    {lvl}
                  </button>
                ))}
              </div>
            </div>
            <div className="kv-row">
              <span className="kv-key">Road Markings</span>
              <button
                type="button"
                aria-label="Toggle road markings"
                className={`filter-chip ${(renderingSettings.roadMarkingsEnabled ?? true) ? "active" : ""}`}
                onClick={() =>
                  onUpdateRenderingSettings?.({
                    roadMarkingsEnabled: !(renderingSettings.roadMarkingsEnabled ?? true),
                  })
                }
              >
                {(renderingSettings.roadMarkingsEnabled ?? true) ? "On" : "Off"}
              </button>
            </div>
          </div>

          <div>
            <div className="kv-row">
              <span className="kv-key">Active 3D Provider</span>
              <span className="kv-value">
                {liveTelemetry?.activeProviderLabel ?? activeProviderMeta?.label ?? "OSM Procedural 3D"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Active Imagery</span>
              <span className="kv-value">{liveTelemetry?.imageryProvider ?? geo.sourceLabel}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Active Terrain</span>
              <span className="kv-value">
                {liveTelemetry?.terrainProvider ?? (geo.terrainUrl ? "Quantized-Mesh" : "AWS Terrarium DEM")}
              </span>
            </div>
            {liveTelemetry?.coverageStatus && (
              <div className="kv-row">
                <span className="kv-key">Coverage Class</span>
                <span className="kv-value">
                  {COVERAGE_STATUS_LABELS[liveTelemetry.coverageStatus]}
                </span>
              </div>
            )}
            <div className="kv-row">
              <span className="kv-key">Photorealistic</span>
              <span className="kv-value">
                {liveTelemetry?.photorealisticCoverage === "available"
                  ? "Available"
                  : liveTelemetry?.photorealisticCoverage === "unavailable"
                    ? "Unavailable"
                    : "Not configured (key unset)"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Est. VRAM Usage</span>
              <span className="kv-value">
                {liveTelemetry?.estimatedVramMb !== null && liveTelemetry?.estimatedVramMb !== undefined
                  ? `~${liveTelemetry.estimatedVramMb} MB`
                  : "Unavailable"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Loaded Tiles / Errors</span>
              <span className="kv-value">
                {liveTelemetry ? `${liveTelemetry.loadedTiles} / ${liveTelemetry.tileErrors}` : "—"}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">
                {liveTelemetry?.renderedCountAvailable === false
                  ? "Buildings (Rendered)"
                  : "Buildings (Real / Est.)"}
              </span>
              <span className="kv-value">
                {!liveTelemetry
                  ? "—"
                  : liveTelemetry.renderedCountAvailable === false
                    ? "Unavailable (3D Tiles)"
                    : `${liveTelemetry.buildingCount ?? 0} (${liveTelemetry.realHeightCount ?? 0} / ${liveTelemetry.estimatedHeightCount ?? 0})`}
              </span>
            </div>
            {liveTelemetry?.proceduralSuppressed &&
              (liveTelemetry.metadataBuildingCount ?? 0) > 0 && (
                <div className="kv-row">
                  <span className="kv-key">Metadata Dataset</span>
                  <span className="kv-value">
                    {liveTelemetry.metadataBuildingCount} (hidden — OpenFreeMap)
                  </span>
                </div>
              )}
            <div className="kv-row">
              <span className="kv-key">GPU Renderer</span>
              <span className="kv-value" style={{ maxWidth: 220, fontSize: 10 }}>
                {liveTelemetry?.gpuRenderer ?? "Open Geography view to inspect"}
              </span>
            </div>
            {liveTelemetry?.jsHeapUsedMb !== null && liveTelemetry?.jsHeapUsedMb !== undefined && (
              <div className="kv-row">
                <span className="kv-key">JS Heap Memory</span>
                <span className="kv-value">
                  {liveTelemetry.jsHeapUsedMb} MB
                  {liveTelemetry.jsHeapLimitMb ? ` / ${liveTelemetry.jsHeapLimitMb} MB` : ""}
                </span>
              </div>
            )}
          </div>
        </div>

        {(providerConfig.fallbackReason || liveTelemetry?.providerMessage) && (
          <p className="muted-note" style={{ marginTop: 6 }}>
            {providerConfig.fallbackReason ?? liveTelemetry?.providerMessage}
          </p>
        )}

        {!providerConfig.googleApiKey && !providerConfig.googleViaIon && (
          <div className="code-block" style={{ marginTop: 8 }}>
            {`# Optional Google Photorealistic 3D Tiles (.env — never commit real keys):\nVITE_GOOGLE_3D_TILES_ENABLED=true\nVITE_GOOGLE_MAPS_API_KEY=your_restricted_map_tiles_api_key\n# Or free-tier Cesium World Terrain & OSM Buildings:\nVITE_CESIUM_ION_TOKEN=your_cesium_ion_token`}
          </div>
        )}
      </div>

      {/* Geography configuration */}
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Geography Data Sources &amp; Providers</h2>
          <StatusBadge
            status={geo.dataConfigured ? "ok" : "not_configured"}
            label={geo.dataConfigured ? "Configured" : "Unconfigured"}
          />
        </div>
        <div className="kv-row">
          <span className="kv-key">Geocoding Provider</span>
          <span className="kv-value">OpenStreetMap Nominatim (debounced &amp; cached)</span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Vector Features</span>
          <span className="kv-value">OpenStreetMap Overpass API (progressive bbox)</span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Imagery Source</span>
          <span className="kv-value">{geo.sourceLabel}</span>
        </div>
        <div className="kv-row">
          <span className="kv-key">OSM Tile URL</span>
          <span className="kv-value">{geo.osmTileUrl ?? "not set"}</span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Terrain Source</span>
          <span className="kv-value">
            {geo.terrainUrl ? geo.terrainUrl : "WGS84 Ellipsoid (offline-safe fallback)"}
          </span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Google Photorealistic 3D Tiles</span>
          <span className="kv-value">
            {geo.google3DTilesEnabled ? "enabled (optional)" : "disabled (optional, not required)"}
          </span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Attribution</span>
          <span className="kv-value">{geo.osmAttribution}</span>
        </div>
        <div style={{ marginTop: 10, borderTop: "1px solid var(--border-subtle)", paddingTop: 8 }}>
          <div className="inspector-title">3D City Providers</div>
          {providerConfig.providers.map((p) => (
            <div className="kv-row" key={p.id}>
              <span className="kv-key">
                {p.label}{" "}
                <span style={{ color: "var(--text-muted)", fontSize: 10 }}>
                  ({p.photogrammetric ? "photogrammetry" : "procedural/model"})
                </span>
              </span>
              <span className="kv-value">
                {p.available ? "ready" : p.requiresKey ? "optional (key unset)" : "optional (unset)"}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
