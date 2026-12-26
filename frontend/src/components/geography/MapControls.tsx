import { useEffect, useRef } from "react";
import {
  Activity,
  ChevronDown,
  ChevronUp,
  RotateCw,
  Box,
  CloudSun,
  Compass,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  TrafficCone,
} from "lucide-react";
import { CAMERA_PRESETS, type CameraPresetId } from "@/geography/config";

interface MapControlsProps {
  isFullscreen: boolean;
  isTilted3D: boolean;
  loadingData: boolean;
  activePreset: CameraPresetId | null;
  diagnosticsOpen: boolean;
  trafficOpen?: boolean;
  environmentOpen?: boolean;
  disasterOpen?: boolean;
  onZoomIn: () => void;
  onZoomOut: () => void;
  onResetCamera: () => void;
  onResetNorth: () => void;
  getHeadingDeg: () => number;
  onResetOrientation: () => void;
  onTiltBy: (deg: number) => void;
  onToggleTilt: () => void;
  onToggleFullscreen: () => void;
  onLoadCurrentView: () => void;
  onSelectPreset: (preset: CameraPresetId) => void;
  onToggleDiagnostics: () => void;
  onToggleTraffic?: () => void;
  onToggleEnvironment?: () => void;
  onToggleDisaster?: () => void;
}

export function MapControls({
  isFullscreen,
  isTilted3D,
  loadingData,
  activePreset,
  diagnosticsOpen,
  trafficOpen,
  environmentOpen,
  disasterOpen,
  onZoomIn,
  onZoomOut,
  onResetCamera,
  onResetNorth,
  getHeadingDeg,
  onResetOrientation,
  onTiltBy,
  onToggleTilt,
  onToggleFullscreen,
  onLoadCurrentView,
  onSelectPreset,
  onToggleDiagnostics,
  onToggleTraffic,
  onToggleEnvironment,
  onToggleDisaster,
}: MapControlsProps) {
  // Rotate the needle directly in the DOM so camera movement causes no React re-renders.
  const needle = useRef<HTMLSpanElement>(null);
  const heading = useRef(getHeadingDeg);
  heading.current = getHeadingDeg;
  useEffect(() => {
    const id = window.setInterval(() => {
      if (needle.current) needle.current.style.transform = `rotate(${-heading.current()}deg)`;
    }, 80);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div className="map-controls" aria-label="Map navigation controls">
      <div className="map-control-group">
        <button type="button" className="map-ctrl-btn" onClick={onResetNorth} title="Compass: face north" aria-label="Compass: face north">
          <span ref={needle} style={{ display: "inline-flex" }}>
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <path d="M7 0L10 7H4Z" fill="#dc2626" />
              <path d="M7 14L4 7H10Z" fill="#94a3b8" />
            </svg>
          </span>
        </button>
        <button type="button" className="map-ctrl-btn" onClick={onResetOrientation} title="Reset orientation" aria-label="Reset orientation">
          <RotateCw size={14} />
        </button>
        <button type="button" className="map-ctrl-btn" onClick={() => onTiltBy(10)} title="Tilt up" aria-label="Tilt up">
          <ChevronUp size={14} />
        </button>
        <button type="button" className="map-ctrl-btn" onClick={() => onTiltBy(-10)} title="Tilt down" aria-label="Tilt down">
          <ChevronDown size={14} />
        </button>
      </div>

      <div className="map-control-group">
        <button
          type="button"
          className="map-ctrl-btn"
          onClick={onZoomIn}
          title="Zoom in"
          aria-label="Zoom in"
        >
          <Plus size={14} />
        </button>
        <button
          type="button"
          className="map-ctrl-btn"
          onClick={onZoomOut}
          title="Zoom out"
          aria-label="Zoom out"
        >
          <Minus size={14} />
        </button>
      </div>

      <div className="map-control-group">
        <button
          type="button"
          className={`map-ctrl-btn ${isTilted3D ? "active" : ""}`}
          onClick={onToggleTilt}
          title={isTilted3D ? "Switch to top-down 2D view" : "Switch to 3D tilted view"}
          aria-label="Toggle 3D tilt"
        >
          <Box size={14} />
        </button>
        <button
          type="button"
          className="map-ctrl-btn"
          onClick={onResetNorth}
          title="Align compass north"
          aria-label="Reset compass north"
        >
          <Compass size={14} />
        </button>
        <button
          type="button"
          className="map-ctrl-btn"
          onClick={onResetCamera}
          title="Reset camera to 3D neighbourhood view"
          aria-label="Reset camera"
        >
          <RotateCcw size={14} />
        </button>
      </div>

      <div className="map-control-group" role="group" aria-label="Camera presets">
        {CAMERA_PRESETS.map((preset) => (
          <button
            key={preset.id}
            type="button"
            className={`map-ctrl-btn map-preset-btn ${activePreset === preset.id ? "active" : ""}`}
            onClick={() => onSelectPreset(preset.id)}
            title={preset.label}
            aria-label={preset.label}
          >
            {preset.shortLabel}
          </button>
        ))}
      </div>

      <div className="map-control-group">
        <button
          type="button"
          className="map-ctrl-btn"
          onClick={onLoadCurrentView}
          disabled={loadingData}
          title="Refresh OSM layers for current viewport center"
          aria-label="Load current viewport"
        >
          <RefreshCw size={13} className={loadingData ? "spin" : undefined} />
        </button>
        {onToggleTraffic && (
          <button
            type="button"
            className={`map-ctrl-btn ${trafficOpen ? "active" : ""}`}
            onClick={onToggleTraffic}
            title="Toggle traffic simulation panel"
            aria-label="Toggle traffic simulation"
          >
            <TrafficCone size={13} />
          </button>
        )}
        {onToggleEnvironment && (
          <button
            type="button"
            className={`map-ctrl-btn ${environmentOpen ? "active" : ""}`}
            onClick={onToggleEnvironment}
            title="Toggle environmental intelligence panel"
            aria-label="Toggle environment panel"
          >
            <CloudSun size={13} />
          </button>
        )}
        {onToggleDisaster && (
          <button
            type="button"
            className={`map-ctrl-btn ${disasterOpen ? "active" : ""}`}
            onClick={onToggleDisaster}
            title="Toggle disaster scenario foundation panel"
            aria-label="Toggle disaster panel"
          >
            <ShieldAlert size={13} />
          </button>
        )}
        <button
          type="button"
          className={`map-ctrl-btn ${diagnosticsOpen ? "active" : ""}`}
          onClick={onToggleDiagnostics}
          title="Toggle 3D rendering diagnostics"
          aria-label="Toggle 3D diagnostics"
        >
          <Activity size={13} />
        </button>
        <button
          type="button"
          className="map-ctrl-btn"
          onClick={onToggleFullscreen}
          title={isFullscreen ? "Exit fullscreen" : "Fullscreen map"}
          aria-label={isFullscreen ? "Exit fullscreen" : "Fullscreen map"}
        >
          {isFullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
        </button>
      </div>
    </div>
  );
}
