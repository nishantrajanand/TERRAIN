import { RefreshCw } from "lucide-react";
import { StatusBadge } from "@/components/common/StatusBadge";
import { getGeographySourceConfig } from "@/geography/config";
import type { OllamaStatusState } from "@/hooks/useOllamaStatus";
import type { SystemStatusState } from "@/hooks/useSystemStatus";

interface OverviewViewProps {
  system: SystemStatusState;
  ollama: OllamaStatusState;
  onNavigateSettings: () => void;
  onNavigateGeography: () => void;
}

export function OverviewView({
  system,
  ollama,
  onNavigateSettings,
  onNavigateGeography,
}: OverviewViewProps) {
  const geo = getGeographySourceConfig();

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h1 className="page-title">TERRAIN Platform Overview</h1>
          <p className="page-subtitle">
            Live system status.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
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
            Refresh Status
          </button>
          <button type="button" className="btn btn-primary" onClick={onNavigateGeography}>
            Open Geography Viewer
          </button>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Backend API</h2>
            <StatusBadge
              status={system.backendReachable ? "ok" : "unavailable"}
              label={system.backendReachable ? "Connected" : "Offline"}
            />
          </div>
          <div className="kv-row">
            <span className="kv-key">Version</span>
            <span className="kv-value">{system.health?.version ?? "—"}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Environment</span>
            <span className="kv-value">{system.health?.environment ?? "—"}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Overall State</span>
            <span className="kv-value">{system.health?.status ?? "unreachable"}</span>
          </div>
          {system.error && <p className="muted-note" style={{ color: "var(--status-err)" }}>{system.error}</p>}
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Database (PostgreSQL + PostGIS)</h2>
            <StatusBadge status={system.health?.database.status ?? "unavailable"} />
          </div>
          <div className="kv-row">
            <span className="kv-key">Configured</span>
            <span className="kv-value">{system.health?.database.configured ? "yes" : "no"}</span>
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
            {system.health?.database.message ?? "Backend unreachable; cannot inspect database state."}
          </p>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Local AI (Ollama)</h2>
            <StatusBadge status={ollama.status?.status ?? "unavailable"} />
          </div>
          <div className="kv-row">
            <span className="kv-key">Selected Model</span>
            <span className="kv-value">{ollama.status?.selected_model ?? "—"}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Model Installed</span>
            <span className="kv-value">
              {ollama.status ? (ollama.status.model_available ? "yes" : "no") : "—"}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Context Window</span>
            <span className="kv-value">
              {ollama.status ? `${ollama.status.policy.context_length} tokens` : "—"}
            </span>
          </div>
          <p className="muted-note">
            {ollama.status?.message ?? ollama.error ?? "Waiting for status check..."}
          </p>
        </div>

        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Geography Foundation</h2>
            <StatusBadge
              status={geo.dataConfigured ? "ok" : "not_configured"}
              label={geo.dataConfigured ? "Configured" : "Empty State"}
            />
          </div>
          <div className="kv-row">
            <span className="kv-key">Renderer</span>
            <span className="kv-value">CesiumJS + Three.js bridge</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Default CRS</span>
            <span className="kv-value">EPSG:{geo.defaultCrsEpsg}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Tile Source</span>
            <span className="kv-value">{geo.sourceLabel}</span>
          </div>
          <div style={{ marginTop: 10 }}>
            <button type="button" className="btn" onClick={onNavigateSettings}>
              Inspect Settings
            </button>
          </div>
        </div>
      </div>

      <div className="card" style={{ marginTop: 12 }}>
        <div className="card-header">
          <h2 className="card-title">Step 0 Scope & Guardrails</h2>
          <span className="badge badge-ok">Foundation Only</span>
        </div>
        <p className="muted-note" style={{ marginTop: 0 }}>
          No city buildings, sensor measurements, traffic flows, flood depths, or project records
          are fabricated. Optional dependencies (Ollama and PostgreSQL/PostGIS) can be offline
          without blocking TERRAIN startup. Cloud AI APIs are not required.
        </p>
      </div>
    </div>
  );
}
