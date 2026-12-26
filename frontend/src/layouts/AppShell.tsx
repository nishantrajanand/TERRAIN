import { useCallback, useEffect, useRef, useState } from "react";
import { EnvironmentAnalyticsView } from "@/components/environment/EnvironmentAnalyticsView";
import { LocationSearchModal } from "@/components/geography/LocationSearchModal";
import { SettingsView } from "@/components/settings/SettingsView";
import { TrafficAnalyticsView } from "@/components/traffic/TrafficAnalyticsView";
import { BottomPanel } from "@/components/workspace/BottomPanel";
import { LeftAIPanel } from "@/components/workspace/LeftAIPanel";
import { CesiumViewer, type ViewerCommand } from "@/geography/CesiumViewer";
import { searchLocations } from "@/services/geographyService";
import { buildSession } from "@/services/sessionSnapshot";
import {
  clearLocalLocation,
  readLocalLocationState,
  updateLocalLocation,
  writeLocalLocationState,
} from "@/geography/locationStorage";
import {
  readRenderingSettings,
  writeRenderingSettings,
  type LiveRenderingTelemetry,
  type RenderingSettings,
} from "@/geography/renderingSettings";
import { useDisasterScenarios } from "@/hooks/useDisasterScenarios";
import { useEarthquakeScreening } from "@/hooks/useEarthquakeScreening";
import { useEnvironmentData } from "@/hooks/useEnvironmentData";
import { useFireScreening } from "@/hooks/useFireScreening";
import { useFloodScreening } from "@/hooks/useFloodScreening";
import { useOllamaStatus } from "@/hooks/useOllamaStatus";
import { useSystemStatus } from "@/hooks/useSystemStatus";
import { useTrafficSimulation } from "@/hooks/useTrafficSimulation";
import { useCollapseOnNarrow } from "@/hooks/useCollapseOnNarrow";
import { LeftSidebar, type NavSection } from "@/layouts/LeftSidebar";
import { TopBar, type ActiveMainView } from "@/layouts/TopBar";
import { getModuleById } from "@/modules/registry";
import {
  fetchSavedLocation,
  saveSelectedLocation,
} from "@/services/geographyService";
import type {
  AreaDataResponse,
  CameraState,
  CursorTelemetry,
  LocationResult,
} from "@/types/geography";

export function AppShell() {
  const initialLocal = readLocalLocationState();

  const [activeView, setActiveView] = useState<ActiveMainView>("geography");
  const [aiCollapsed, setAiCollapsed] = useState(() => window.innerWidth < 1024);

  const [navCollapsed, setNavCollapsed] = useState(() => window.innerWidth < 1280);
  const [layersRequest, setLayersRequest] = useState(0);
  const [layersSection, setLayersSection] = useState<"layers" | "infrastructure" | null>(null);
  const closeSection = () => setLayersSection(null);

  useCollapseOnNarrow(() => setAiCollapsed(true));

  const [activeLocation, setActiveLocation] = useState<LocationResult | null>(
    initialLocal.location,
  );
  const [savedCamera, setSavedCamera] = useState<CameraState | null>(
    initialLocal.camera,
  );
  const [recentLocations, setRecentLocations] = useState<LocationResult[]>(
    initialLocal.recent_locations,
  );
  const [locationPickerOpen, setLocationPickerOpen] = useState<boolean>(
    initialLocal.location === null,
  );

  const [telemetry, setTelemetry] = useState<CursorTelemetry>({
    lat: initialLocal.location?.lat ?? null,
    lon: initialLocal.location?.lon ?? null,
    cameraHeightM: null,
    headingDeg: null,
    pitchDeg: null,
  });
  const [areaData, setAreaData] = useState<AreaDataResponse | null>(null);
  const [areaError, setAreaError] = useState<string | null>(null);
  const [renderingSettings, setRenderingSettings] = useState<RenderingSettings>(
    () => readRenderingSettings(),
  );
  const [liveTelemetry, setLiveTelemetry] = useState<LiveRenderingTelemetry | null>(null);
  const [trafficPanelOpen, setTrafficPanelOpen] = useState(false);
  const [envPanelOpen, setEnvPanelOpen] = useState(false);
  const [disasterPanelOpen, setDisasterPanelOpen] = useState(false);
  const [analyticsTab, setAnalyticsTab] = useState<"traffic" | "environment">("traffic");

  const traffic = useTrafficSimulation();
  const environment = useEnvironmentData(activeLocation);
  const disaster = useDisasterScenarios(activeLocation);
  const flood = useFloodScreening(
    disaster.activeScenario?.scenario_id ?? null,
    disaster.activeScenario?.scenario_type === "FLOOD",
  );
  const fire = useFireScreening(
    disaster.activeScenario?.scenario_id ?? null,
    disaster.activeScenario?.scenario_type === "FIRE",
  );
  const earthquake = useEarthquakeScreening(
    disaster.activeScenario?.scenario_id ?? null,
    disaster.activeScenario?.scenario_type === "EARTHQUAKE",
  );
  void getModuleById;

  const handleUpdateRenderingSettings = useCallback(
    (patch: Partial<RenderingSettings>) => {
      setRenderingSettings((prev) => {
        const next = { ...prev, ...patch };
        writeRenderingSettings(next);
        return next;
      });
    },
    [],
  );

  const cameraSaveTimerRef = useRef<number | null>(null);
  const system = useSystemStatus();
  const ollama = useOllamaStatus();

  // Reconcile localStorage state with backend persisted location state on boot.
  useEffect(() => {
    let cancelled = false;
    async function syncFromBackend() {
      try {
        const backendState = await fetchSavedLocation();
        if (cancelled) return;
        if (backendState.recent_locations.length > 0) {
          setRecentLocations(backendState.recent_locations);
        }
        if (!initialLocal.location && backendState.location) {
          setActiveLocation(backendState.location);
          setSavedCamera(backendState.camera);
          setLocationPickerOpen(false);
          writeLocalLocationState(backendState);
        }
      } catch {
        // Backend offline — continue with localStorage state seamlessly.
      }
    }
    void syncFromBackend();
    return () => {
      cancelled = true;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const [viewerCommand, setViewerCommand] = useState<ViewerCommand | null>(null);
  const mapStateRef = useRef<{ layers: any[]; selected: object | null }>({ layers: [], selected: null });
  const handleMapState = useCallback((state: { layers: any[]; selected: object | null }) => {
    mapStateRef.current = state;
  }, []);

  const viewportRef = useRef<() => object | null>(() => null);
  const registerViewport = useCallback((read: () => object | null) => {
    viewportRef.current = read;
  }, []);
  const handleSelectLocation = useCallback((location: LocationResult) => {
    const nextState = updateLocalLocation(location, null);
    setActiveLocation(location);
    setSavedCamera(null);
    setRecentLocations(nextState.recent_locations);
    setLocationPickerOpen(false);
    setActiveView("geography");
    setAreaData(null);
    setAreaError(null);
    void saveSelectedLocation(location, null).catch(() => {
      // Local persistence already updated; backend sync is best-effort when offline.
    });
  }, []);

  const handleCameraPersist = useCallback(
    (camera: CameraState) => {
      if (!activeLocation) return;
      updateLocalLocation(activeLocation, camera);
      if (cameraSaveTimerRef.current) {
        window.clearTimeout(cameraSaveTimerRef.current);
      }
      cameraSaveTimerRef.current = window.setTimeout(() => {
        void saveSelectedLocation(activeLocation, camera).catch(() => {});
      }, 1500);
    },
    [activeLocation],
  );

  const handleAreaLoaded = useCallback(
    (area: AreaDataResponse | null, err: string | null) => {
      setAreaData(area);
      setAreaError(err);
    },
    [],
  );

  const handleOpenChangeLocation = useCallback(() => {
    setLocationPickerOpen(true);
  }, []);

  // Keep reference to clearLocalLocation unused-free if needed later
  void clearLocalLocation;

  const handleSelectView = useCallback((view: ActiveMainView) => {
    if (view === "simulation") {
      setActiveView("geography");
      setEnvPanelOpen(false);
      setDisasterPanelOpen(false);
      setTrafficPanelOpen(true);
      return;
    }
    if (view === "analytics") {
      void traffic.refreshAnalytics();
    }
    setActiveView(view);
  }, [traffic]);

  const handleToggleTrafficPanel = useCallback(() => {
    setTrafficPanelOpen((prev) => {
      const next = !prev;
      if (next) {
        setEnvPanelOpen(false);
        setDisasterPanelOpen(false);
      }
      return next;
    });
  }, []);

  const handleToggleEnvPanel = useCallback(() => {
    setEnvPanelOpen((prev) => {
      const next = !prev;
      if (next) {
        setTrafficPanelOpen(false);
        setDisasterPanelOpen(false);
        if (!environment.analytics && !environment.loading && activeLocation) {
          void environment.refresh();
        }
      }
      return next;
    });
  }, [environment, activeLocation]);

  const handleToggleDisasterPanel = useCallback(() => {
    setDisasterPanelOpen((prev) => {
      const next = !prev;
      if (next) {
        setTrafficPanelOpen(false);
        setEnvPanelOpen(false);
        void disaster.refresh();
      }
      return next;
    });
  }, [disaster]);

  const handleOpenEnvironmentAnalytics = useCallback(() => {
    setAnalyticsTab("environment");
    if (!environment.analytics && !environment.loading && activeLocation) {
      void environment.refresh();
    }
    setActiveView("analytics");
  }, [environment, activeLocation]);

  const handleOpenTrafficAnalytics = useCallback(() => {
    setAnalyticsTab("traffic");
    void traffic.refreshAnalytics();
    setActiveView("analytics");
  }, [traffic]);

  const activeSection: NavSection =
    activeView === "settings" ? "settings"
    : trafficPanelOpen ? "traffic"
    : envPanelOpen ? "environment"
    : disasterPanelOpen ? "disasters"
    : layersSection ?? "explore";

  function handleSelectSection(section: NavSection) {
    if (section === "settings") return setActiveView("settings");
    if (section === "assistant") return setAiCollapsed((c) => !c);
    setActiveView("geography");
    if (section === "traffic") { if (!trafficPanelOpen) handleToggleTrafficPanel(); return; }
    if (section === "environment") { if (!envPanelOpen) handleToggleEnvPanel(); return; }
    if (section === "disasters") { if (!disasterPanelOpen) handleToggleDisasterPanel(); return; }
    setTrafficPanelOpen(false);
    setEnvPanelOpen(false);
    setDisasterPanelOpen(false);
    if (section === "explore") return setLayersSection(null);
    setLayersSection(section);
    if (section === "layers") setLayersRequest((n) => n + 1);
  }

  function renderMainContent() {
    switch (activeView) {
      case "geography":
        return (
          <CesiumViewer
            layersRequest={layersRequest}
            infrastructureOpen={layersSection === "infrastructure" && !trafficPanelOpen && !envPanelOpen && !disasterPanelOpen}
            onCloseInfrastructure={closeSection}
            command={viewerCommand}
            onMapState={handleMapState}
            registerViewport={registerViewport}
            location={activeLocation}
            initialCamera={savedCamera}
            renderingSettings={renderingSettings}
            traffic={traffic}
            trafficPanelOpen={trafficPanelOpen}
            onToggleTrafficPanel={handleToggleTrafficPanel}
            onOpenTrafficAnalytics={handleOpenTrafficAnalytics}
            environment={environment}
            environmentPanelOpen={envPanelOpen}
            onToggleEnvironmentPanel={handleToggleEnvPanel}
            onOpenEnvironmentAnalytics={handleOpenEnvironmentAnalytics}
            disaster={disaster}
            flood={flood}
            fire={fire}
            earthquake={earthquake}
            disasterPanelOpen={disasterPanelOpen}
            onToggleDisasterPanel={handleToggleDisasterPanel}
            onOpenLocationPicker={handleOpenChangeLocation}
            onTelemetryChange={setTelemetry}
            onAreaLoaded={handleAreaLoaded}
            onCameraPersist={handleCameraPersist}
            onUpdateRenderingSettings={handleUpdateRenderingSettings}
            onLiveTelemetryChange={setLiveTelemetry}
          />
        );
      case "simulation":
        return null;
      case "analytics":
        return (
          <div style={{ display: "flex", flexDirection: "column", height: "100%", overflow: "hidden" }}>
            <div
              style={{
                display: "flex",
                gap: 6,
                padding: "8px 16px 0",
                borderBottom: "1px solid var(--border-subtle)",
                background: "var(--bg-panel)",
              }}
              role="tablist"
              aria-label="Analytics modules"
            >
              <button
                type="button"
                role="tab"
                aria-selected={analyticsTab === "traffic"}
                className={`env-tab ${analyticsTab === "traffic" ? "active" : ""}`}
                style={{ padding: "0 12px", height: 30, fontSize: 12 }}
                onClick={() => setAnalyticsTab("traffic")}
              >
                Traffic Analytics
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={analyticsTab === "environment"}
                className={`env-tab ${analyticsTab === "environment" ? "active" : ""}`}
                style={{ padding: "0 12px", height: 30, fontSize: 12 }}
                onClick={() => {
                  setAnalyticsTab("environment");
                  if (!environment.analytics && !environment.loading && activeLocation) {
                    void environment.refresh();
                  }
                }}
              >
                Environmental Analytics
              </button>
            </div>
            <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>
              {analyticsTab === "traffic" ? (
                <TrafficAnalyticsView
                  analytics={traffic.analytics}
                  onRefresh={() => void traffic.refreshAnalytics()}
                  onBackToMap={() => setActiveView("geography")}
                />
              ) : (
                <EnvironmentAnalyticsView
                  analytics={environment.analytics}
                  loading={environment.loading}
                  onRefresh={() => void environment.refresh()}
                  onBackToMap={() => setActiveView("geography")}
                />
              )}
            </div>
          </div>
        );
      case "settings":
        return (
          <SettingsView
            system={system}
            ollama={ollama}
            renderingSettings={renderingSettings}
            liveTelemetry={liveTelemetry}
            onUpdateRenderingSettings={handleUpdateRenderingSettings}
          />
        );
    }
  }

  return (
    <div className="app-shell">
      <TopBar
        activeView={activeView}
        activeLocation={activeLocation}
        onSelectView={handleSelectView}
        onChangeLocation={handleOpenChangeLocation}
      />

      <div className="workspace-body">
        <LeftSidebar
          active={activeSection}
          collapsed={navCollapsed}
          onToggleCollapse={() => setNavCollapsed((c) => !c)}
          onSelect={handleSelectSection}
        />
        <LeftAIPanel
          ollama={ollama}
          activeLocation={activeLocation}
          collapsed={aiCollapsed}
          onToggleCollapse={() => setAiCollapsed((c) => !c)}
          onOpenSettings={() => setActiveView("settings")}
          onTrafficToolExecuted={() => {
            void traffic.refreshStatus();
            void traffic.refreshAnalytics();
          }}
          onEnvironmentToolExecuted={() => {
            void environment.refresh();
          }}
          activeDisasterScenarioId={disaster.activeScenario?.scenario_id ?? null}
          getSession={(previous) =>
            buildSession({ previous, viewport: viewportRef.current(), city: activeLocation, camera: savedCamera, area: areaData,
              environment: environment.analytics as Record<string, any> | null, map: mapStateRef.current })
          }
          onAssistantAction={async ({ type, target, enabled, lat, lon }) => {
            if (type === "change_city") {
              const found = (await searchLocations(target, { limit: 1 })).results[0];
              if (!found) throw new Error(`No location found for "${target}".`);
              handleSelectLocation(found);
              return `Switched to ${found.display_name}.`;
            }
            if (type === "set_layer" || type === "fly_to") {
              setActiveView("geography");
              setViewerCommand(type === "set_layer"
                ? { type, layer: target, enabled: Boolean(enabled), nonce: Date.now() }
                : { type, lat: lat!, lon: lon!, nonce: Date.now() });
              return `Requested: ${type} ${target}.`;
            }
            if (type === "show_view") {
              handleSelectView(target as ActiveMainView);
              return "";
            }
            setActiveView("geography");
            setTrafficPanelOpen(target === "traffic");
            setEnvPanelOpen(target === "environment");
            setDisasterPanelOpen(target === "disaster");
            return "";
          }}
        />

        <div className="center-column">
          <main className="central-workspace">{renderMainContent()}</main>
          <BottomPanel
            telemetry={telemetry}
            areaData={areaData}
            areaError={areaError}
            trafficState={traffic.simState}
            onOpenTrafficAnalytics={() => handleSelectView("analytics")}
          />
        </div>
      </div>

      <LocationSearchModal
        isOpen={locationPickerOpen}
        isFirstLaunch={activeLocation === null}
        recentLocations={recentLocations}
        onSelectLocation={handleSelectLocation}
        onClose={activeLocation ? () => setLocationPickerOpen(false) : undefined}
      />
    </div>
  );
}
