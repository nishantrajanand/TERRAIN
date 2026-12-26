import { StatusBadge } from "@/components/common/StatusBadge";
import { getGeographySourceConfig } from "@/geography/config";
import type { ViewerState } from "@/geography/types";
import type { OllamaStatusState } from "@/hooks/useOllamaStatus";
import type { SystemStatusState } from "@/hooks/useSystemStatus";
import type { ModuleDefinition } from "@/modules/registry";

interface RightInspectorProps {
  activeModule: ModuleDefinition;
  system: SystemStatusState;
  ollama: OllamaStatusState;
  viewerState: ViewerState;
}

export function RightInspector({
  activeModule,
  system,
  ollama,
  viewerState,
}: RightInspectorProps) {
  const geo = getGeographySourceConfig();

  return (
    <aside className="sidebar-right" aria-label="Contextual inspector">
      <div className="panel-header">
        <span>Inspector</span>
      </div>

      <section className="inspector-section">
        <div className="inspector-title">Selected Object</div>
        <div
          style={{
            border: "1px dashed var(--border-strong)",
            borderRadius: "var(--radius-sm)",
            padding: "10px",
            color: "var(--text-muted)",
            fontSize: 11.5,
          }}
        >
          No feature selected.
        </div>
      </section>

      <section className="inspector-section">
        <div className="inspector-title">Active Module</div>
        <div className="kv-row">
          <span className="kv-key">Name</span>
          <span className="kv-value">{activeModule.label}</span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Status</span>
          <span className="kv-value">
            {activeModule.implemented ? "foundation ready" : "not implemented"}
          </span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Target</span>
          <span className="kv-value">{activeModule.plannedStep}</span>
        </div>
        <p className="muted-note">{activeModule.description}</p>
      </section>

      <section className="inspector-section">
        <div className="inspector-title">Data Sources</div>
        <div className="kv-row">
          <span className="kv-key">Backend API</span>
          <StatusBadge
            status={system.backendReachable ? "ok" : "unavailable"}
            label={system.backendReachable ? "OK" : "Offline"}
          />
        </div>
        <div className="kv-row">
          <span className="kv-key">PostgreSQL</span>
          <StatusBadge status={system.health?.database.status ?? "unavailable"} />
        </div>
        <div className="kv-row">
          <span className="kv-key">Ollama AI</span>
          <StatusBadge status={ollama.status?.status ?? "unavailable"} />
        </div>
        <div className="kv-row">
          <span className="kv-key">OSM Tiles</span>
          <StatusBadge
            status={geo.dataConfigured ? "ok" : "not_configured"}
            label={geo.dataConfigured ? "Set" : "None"}
          />
        </div>
        <div className="kv-row">
          <span className="kv-key">Cesium Viewer</span>
          <span className="kv-value">{viewerState}</span>
        </div>
        <div className="kv-row">
          <span className="kv-key">Three.js Bridge</span>
          <span className="kv-value">standby</span>
        </div>
      </section>
    </aside>
  );
}
