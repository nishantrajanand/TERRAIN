import { Activity, X } from "lucide-react";
import type { InputTelemetry } from "@/geography/cameraController";
import type { BuildingRenderDiagnostics } from "@/geography/layerBuilder";
import type { QualityProfile } from "@/geography/renderingSettings";

export type RenderQualityMode = QualityProfile;

interface DiagnosticsPanelProps {
  diagnostics: BuildingRenderDiagnostics | null;
  cameraTelemetry: {
    altitudeM: number | null;
    pitchDeg: number | null;
    headingDeg: number | null;
  };
  inputTelemetry: InputTelemetry;
  webglRenderer: string | null;
  renderError: string | null;
  qualityMode: RenderQualityMode;
  onChangeQualityMode: (mode: RenderQualityMode) => void;
  onClose: () => void;
}

export function DiagnosticsPanel({
  diagnostics,
  cameraTelemetry,
  inputTelemetry,
  webglRenderer,
  renderError,
  qualityMode,
  onChangeQualityMode,
  onClose,
}: DiagnosticsPanelProps) {
  const photoLabel =
    diagnostics?.photorealisticCoverage === "available"
      ? "Available"
      : diagnostics?.photorealisticCoverage === "unavailable"
        ? "Unavailable"
        : "Key unset";

  return (
    <aside className="diagnostics-panel" aria-label="3D rendering diagnostics">
      <div className="layer-manager-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Activity size={13} color="var(--accent)" />
          <span>3D Diagnostics</span>
        </div>
        <button
          type="button"
          className="btn btn-ghost"
          style={{ height: 20, padding: "0 4px" }}
          onClick={onClose}
          aria-label="Close 3D diagnostics"
        >
          <X size={13} />
        </button>
      </div>

      <div
        className="feature-inspector-body"
        style={{ maxHeight: 460, overflowY: "auto", padding: "8px 10px" }}
      >
        <div className="kv-row" style={{ marginBottom: 4 }}>
          <span className="kv-key">Quality</span>
          <div style={{ display: "flex", gap: 3 }}>
            {(
              [
                ["quality", "Quality"],
                ["balanced", "Balanced"],
                ["performance", "Perf"],
              ] as [QualityProfile, string][]
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`filter-chip ${qualityMode === id ? "active" : ""}`}
                onClick={() => onChangeQualityMode(id)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {diagnostics ? (
          <>
            <div className="kv-row">
              <span className="kv-key">3D Provider</span>
              <span className="kv-value">{diagnostics.activeProvider}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Photorealistic</span>
              <span
                className="kv-value"
                style={{
                  color:
                    diagnostics.photorealisticCoverage === "available"
                      ? "var(--status-ok)"
                      : "var(--status-warn)",
                }}
              >
                {photoLabel}
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Terrain</span>
              <span className="kv-value">{diagnostics.terrainProvider}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Imagery</span>
              <span className="kv-value">{diagnostics.imageryProvider}</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Tiles / Errors</span>
              <span className="kv-value">
                {diagnostics.loadedTiles ?? 0} / {diagnostics.tileErrors ?? 0}
              </span>
            </div>
            {diagnostics.coverageStatus && (
              <div className="kv-row">
                <span className="kv-key">Coverage</span>
                <span className="kv-value">{diagnostics.coverageStatus}</span>
              </div>
            )}
            {diagnostics.externalTilesetActive && !diagnostics.renderedCountAvailable ? (
              <>
                <div className="kv-row">
                  <span className="kv-key">Buildings (Rendered)</span>
                  <span
                    className="kv-value"
                    title={
                      diagnostics.buildingCountNote ??
                      "Active 3D Tiles provider does not expose a unique building count."
                    }
                  >
                    Unavailable
                  </span>
                </div>
                <div className="kv-row">
                  <span className="kv-key">Real / Estimated</span>
                  <span className="kv-value">Unavailable</span>
                </div>
                {diagnostics.proceduralSuppressed && (diagnostics.metadataBuildings ?? 0) > 0 && (
                  <div className="kv-row">
                    <span className="kv-key">Metadata (hidden)</span>
                    <span
                      className="kv-value"
                      title="OpenFreeMap building metadata kept off-scene to prevent duplicate geometry."
                    >
                      {diagnostics.metadataBuildings} (OpenFreeMap)
                    </span>
                  </div>
                )}
              </>
            ) : (
              <>
                <div className="kv-row">
                  <span className="kv-key">Buildings (Vis.)</span>
                  <span className="kv-value">
                    {diagnostics.visible} / {diagnostics.addedToScene}
                  </span>
                </div>
                {diagnostics.receivedFromTiles !== undefined && (
                  <>
                    <div className="kv-row">
                      <span className="kv-key">Received (tiles)</span>
                      <span className="kv-value">{diagnostics.receivedFromTiles}</span>
                    </div>
                    <div className="kv-row">
                      <span className="kv-key">Valid / Retained</span>
                      <span className="kv-value">
                        {diagnostics.validGeometry} /{" "}
                        {diagnostics.retainedAfterCap ?? diagnostics.received}
                      </span>
                    </div>
                    <div className="kv-row">
                      <span className="kv-key">Hidden / Capped</span>
                      <span className="kv-value">
                        {diagnostics.hiddenByCapOrFilter ??
                          Math.max(0, diagnostics.receivedFromTiles - diagnostics.visible)}
                      </span>
                    </div>
                  </>
                )}
                <div className="kv-row">
                  <span className="kv-key">Real / Estimated</span>
                  <span className="kv-value">
                    {diagnostics.realHeight} / {diagnostics.estimatedHeight}
                  </span>
                </div>
              </>
            )}
            <div className="kv-row">
              <span className="kv-key">Est. VRAM</span>
              <span className="kv-value">
                {diagnostics.estimatedVramMb !== null && diagnostics.estimatedVramMb !== undefined
                  ? `~${diagnostics.estimatedVramMb} MB`
                  : "Unavailable"}
              </span>
            </div>
            {diagnostics.fallbackReason && (
              <div className="kv-row" style={{ alignItems: "flex-start" }}>
                <span className="kv-key">Fallback</span>
                <span
                  className="kv-value"
                  style={{ fontSize: 9.5, color: "var(--text-secondary)", maxWidth: 190 }}
                >
                  {diagnostics.fallbackReason}
                </span>
              </div>
            )}
          </>
        ) : (
          <p className="muted-note" style={{ margin: "4px 0" }}>
            Waiting for 3D scene load…
          </p>
        )}

        <div className="inspector-source-note">
          <div className="kv-row">
            <span className="kv-key">Camera Alt</span>
            <span className="kv-value">
              {cameraTelemetry.altitudeM !== null
                ? `${cameraTelemetry.altitudeM.toFixed(0)} m`
                : "—"}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Pitch / Heading</span>
            <span className="kv-value">
              {cameraTelemetry.pitchDeg !== null
                ? `${cameraTelemetry.pitchDeg.toFixed(1)}°`
                : "—"}{" "}
              /{" "}
              {cameraTelemetry.headingDeg !== null
                ? `${cameraTelemetry.headingDeg.toFixed(1)}°`
                : "—"}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Wheel Events</span>
            <span
              className="kv-value"
              style={{
                color:
                  inputTelemetry.wheelEventsReceived > 0
                    ? "var(--status-ok)"
                    : "var(--text-muted)",
              }}
            >
              {inputTelemetry.wheelEventsReceived}
              {inputTelemetry.lastWheelDelta !== null
                ? ` (${inputTelemetry.lastWheelDelta})`
                : ""}
            </span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Last Input</span>
            <span className="kv-value">{inputTelemetry.lastInteraction}</span>
          </div>
          {webglRenderer && (
            <div className="kv-row" style={{ alignItems: "flex-start", marginTop: 2 }}>
              <span className="kv-key">GPU</span>
              <span className="kv-value" style={{ maxWidth: 195, fontSize: 9.5, lineHeight: 1.3 }}>
                {webglRenderer}
              </span>
            </div>
          )}
          {renderError && (
            <p className="muted-note" style={{ color: "var(--status-err)", marginTop: 4 }}>
              {renderError}
            </p>
          )}
        </div>
      </div>
    </aside>
  );
}
