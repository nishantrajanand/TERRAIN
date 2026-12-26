import type { ModuleDefinition } from "@/modules/registry";

interface ModulePlaceholderProps {
  module: ModuleDefinition;
  onNavigateGeography: () => void;
  onNavigateOverview: () => void;
}

export function ModulePlaceholder({
  module,
  onNavigateGeography,
  onNavigateOverview,
}: ModulePlaceholderProps) {
  const Icon = module.icon;

  return (
    <div className="page-container">
      <div className="page-header">
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Icon size={20} color="var(--text-secondary)" />
          <div>
            <h1 className="page-title">{module.label}</h1>
            <p className="page-subtitle">{module.description}</p>
          </div>
        </div>
        <span className="badge badge-not_configured">Planned: {module.plannedStep}</span>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Implementation Status</h2>
          <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
            not_implemented
          </span>
        </div>
        <p className="muted-note" style={{ marginTop: 0 }}>
          This module is intentionally deferred until after Step 0 foundation approval.
          No placeholder simulation outputs, synthetic metrics, or fake geographical features are shown.
        </p>

        <div style={{ marginTop: 14 }}>
          <div className="inspector-title">Required Data & Dependencies</div>
          <ul style={{ margin: 0, paddingLeft: 18, color: "var(--text-secondary)", fontSize: 12 }}>
            {module.requiredData.map((item) => (
              <li key={item} style={{ padding: "2px 0" }}>
                {item}
              </li>
            ))}
          </ul>
        </div>

        <div style={{ display: "flex", gap: 8, marginTop: 16 }}>
          <button type="button" className="btn btn-primary" onClick={onNavigateGeography}>
            Return to Geography
          </button>
          <button type="button" className="btn" onClick={onNavigateOverview}>
            System Overview
          </button>
        </div>
      </div>
    </div>
  );
}
