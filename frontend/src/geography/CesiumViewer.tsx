import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Globe, MapPin } from "lucide-react";
import { BuildingSearch } from "@/components/geography/BuildingSearch";
import {
  DiagnosticsPanel,
  type RenderQualityMode,
} from "@/components/geography/DiagnosticsPanel";
import { FeatureInspector } from "@/components/geography/FeatureInspector";
import { LayerManager } from "@/components/geography/LayerManager";
import { InfrastructurePanel } from "@/components/geography/InfrastructurePanel";
import { MapControls } from "@/components/geography/MapControls";
import { DisasterPanel } from "@/components/disaster/DisasterPanel";
import { EnvironmentPanel } from "@/components/environment/EnvironmentPanel";
import { TrafficPanel } from "@/components/traffic/TrafficPanel";
import { buildBuildingIntelligence } from "@/geography/buildingIntelligence";
import {
  MirrorCameraController,
  type InputTelemetry,
} from "@/geography/cameraController";
import {
  getCity3DProviders,
  REEARTH_BUILDINGS_URL,
} from "@/geography/cityProviders";
import {
  CAMERA_PRESETS,
  computeSafeBBox,
  DEFAULT_CAMERA_PRESET,
  DEFAULT_LAYER_VISIBILITY,
  getGeographySourceConfig,
  LAYER_LABELS,
  type CameraPresetId,
} from "@/geography/config";
import {
  createVectorLayerSources,
  disposeBuildingPrimitives,
  populateSceneLayers,
  type BuildingPrimitiveGroup,
  type BuildingRenderDiagnostics,
  type CesiumModule,
  type FeatureMetadataRecord,
  type SceneMetadataContext,
  type VectorLayerSources,
} from "@/geography/layerBuilder";
import {
  COVERAGE_STATUS_LABELS,
  DEFAULT_RENDERING_SETTINGS,
  QUALITY_PRESETS,
  type CoverageStatus,
  type LiveRenderingTelemetry,
  type QualityProfile,
  type RenderingSettings,
} from "@/geography/renderingSettings";
import {
  createTerrariumTerrainProvider,
  type TerrariumTerrainHandle,
} from "@/geography/terrariumTerrain";
import {
  GlobalTileStreamer,
  latLonToSlippy,
} from "@/geography/tileStreamer";
import { publishEvacuationMap, selectEvacuationItem } from "@/geography/evacuationMapStore";
import { DisasterLayerController } from "@/geography/disasterLayer";
import { EarthquakeLayerController } from "@/geography/earthquakeLayer";
import { selectSpatiallyRepresentative } from "@/geography/earthquakeSampling";
import { EnvironmentLayerController } from "@/geography/environmentLayer";
import { FireLayerController } from "@/geography/fireLayer";
import { FloodLayerController } from "@/geography/floodLayer";
import { TrafficLayerController } from "@/geography/trafficLayer";
import type { ViewerState } from "@/geography/types";
import type { UseDisasterScenariosResult } from "@/hooks/useDisasterScenarios";
import type { UseEarthquakeScreeningResult } from "@/hooks/useEarthquakeScreening";
import type { UseEnvironmentDataResult } from "@/hooks/useEnvironmentData";
import type { UseFireScreeningResult } from "@/hooks/useFireScreening";
import type { UseFloodScreeningResult } from "@/hooks/useFloodScreening";
import type { UseTrafficSimulationResult } from "@/hooks/useTrafficSimulation";
import { fetchAreaData, inspectBuildingApi, refreshAreaData } from "@/services/geographyService";
import type { BuildingSearchResult } from "@/types/buildingIntelligence";
import type {
  AreaDataResponse,
  BuildingFeature,
  CameraState,
  CategoryFilterState,
  CursorTelemetry,
  DataOrigin,
  LayerId,
  LayerLoadStatus,
  LayerUIState,
  LocationResult,
  SelectedFeatureInfo,
} from "@/types/geography";

export type ViewerCommand =
  | { type: "set_layer"; layer: string; enabled: boolean; nonce: number }
  | { type: "fly_to"; lat: number; lon: number; nonce: number };

interface CesiumViewerProps {
  command?: ViewerCommand | null;
  registerViewport?: (read: () => object | null) => void;
  onMapState?: (state: { layers: LayerUIState[]; selected: SelectedFeatureInfo | null }) => void;
  location: LocationResult | null;
  initialCamera: CameraState | null;
  renderingSettings?: RenderingSettings;
  traffic?: UseTrafficSimulationResult;
  trafficPanelOpen?: boolean;
  layersRequest?: number;
  infrastructureOpen?: boolean;
  onCloseInfrastructure?: () => void;
  onToggleTrafficPanel?: () => void;
  onOpenTrafficAnalytics?: () => void;
  environment?: UseEnvironmentDataResult;
  environmentPanelOpen?: boolean;
  onToggleEnvironmentPanel?: () => void;
  onOpenEnvironmentAnalytics?: () => void;
  disaster?: UseDisasterScenariosResult;
  flood?: UseFloodScreeningResult;
  fire?: UseFireScreeningResult;
  earthquake?: UseEarthquakeScreeningResult;
  disasterPanelOpen?: boolean;
  onToggleDisasterPanel?: () => void;
  onOpenLocationPicker: () => void;
  onTelemetryChange?: (telemetry: CursorTelemetry) => void;
  onAreaLoaded?: (area: AreaDataResponse | null, error: string | null) => void;
  onViewerStateChange?: (state: ViewerState) => void;
  onCameraPersist?: (camera: CameraState) => void;
  onUpdateRenderingSettings?: (patch: Partial<RenderingSettings>) => void;
  onLiveTelemetryChange?: (telemetry: LiveRenderingTelemetry) => void;
}

const ALL_LAYER_IDS: LayerId[] = [
  "imagery",
  "terrain",
  "buildings",
  "roads",
  "railways",
  "bridges",
  "tunnels",
  "parks",
  "water",
  "facilities",
];

function buildInitialLayers(
  visibility: Record<LayerId, boolean>,
  imageryStatus: LayerLoadStatus,
  terrainStatus: LayerLoadStatus,
): LayerUIState[] {
  return ALL_LAYER_IDS.map((id) => ({
    id,
    label: LAYER_LABELS[id],
    visible: visibility[id],
    status:
      id === "imagery" ? imageryStatus : id === "terrain" ? terrainStatus : "idle",
    featureCount: 0,
    quality: "real",
    source:
      id === "imagery"
        ? "OpenStreetMap Raster Tiles"
        : id === "terrain"
          ? "WGS84 Ellipsoid (default)"
          : "OpenStreetMap Overpass API",
    attribution: "© OpenStreetMap contributors",
    note: null,
  }));
}

function getWebGLRendererString(viewer: import("cesium").Viewer): string {
  try {
    const gl = viewer.scene.canvas.getContext("webgl2") || viewer.scene.canvas.getContext("webgl");
    if (!gl) return "unavailable";
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    if (ext) {
      return String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL));
    }
    return String(gl.getParameter(gl.RENDERER));
  } catch {
    return "unknown";
  }
}

export function CesiumViewer({
  command,
  registerViewport,
  onMapState,
  location,
  initialCamera,
  renderingSettings = DEFAULT_RENDERING_SETTINGS,
  traffic,
  trafficPanelOpen = false,
  onToggleTrafficPanel,
  layersRequest,
  infrastructureOpen,
  onCloseInfrastructure,
  onOpenTrafficAnalytics,
  environment,
  environmentPanelOpen = false,
  onToggleEnvironmentPanel,
  onOpenEnvironmentAnalytics,
  disaster,
  flood,
  fire,
  earthquake,
  disasterPanelOpen = false,
  onToggleDisasterPanel,
  onOpenLocationPicker,
  onTelemetryChange,
  onAreaLoaded,
  onViewerStateChange,
  onCameraPersist,
  onUpdateRenderingSettings,
  onLiveTelemetryChange,
}: CesiumViewerProps) {
  const geoConfig = useMemo(() => getGeographySourceConfig(), []);
  const cityProviders = useMemo(
    () => getCity3DProviders(renderingSettings.preferredProvider),
    [renderingSettings.preferredProvider],
  );
  const cityProvidersRef = useRef(cityProviders);
  cityProvidersRef.current = cityProviders;
  const renderingSettingsRef = useRef(renderingSettings);
  renderingSettingsRef.current = renderingSettings;
  const onLiveTelemetryRef = useRef(onLiveTelemetryChange);
  onLiveTelemetryRef.current = onLiveTelemetryChange;
  const onUpdateSettingsRef = useRef(onUpdateRenderingSettings);
  onUpdateSettingsRef.current = onUpdateRenderingSettings;
  const shellRef = useRef<HTMLDivElement | null>(null);
  const cesiumContainerRef = useRef<HTMLDivElement | null>(null);

  const cesiumRef = useRef<CesiumModule | null>(null);
  const viewerRef = useRef<import("cesium").Viewer | null>(null);
  const cameraCtrlRef = useRef<MirrorCameraController | null>(null);
  const sourcesRef = useRef<VectorLayerSources | null>(null);
  const buildingPrimitivesRef = useRef<BuildingPrimitiveGroup | null>(null);
  const imageryLayerRef = useRef<import("cesium").ImageryLayer | null>(null);
  const externalTilesetRef = useRef<import("cesium").Cesium3DTileset | null>(null);
  const localModelRef = useRef<import("cesium").Model | null>(null);
  const terrariumRef = useRef<TerrariumTerrainHandle | null>(null);
  const streamerRef = useRef<GlobalTileStreamer>(new GlobalTileStreamer());
  const trafficLayerRef = useRef<TrafficLayerController | null>(null);
  const trafficRef = useRef<UseTrafficSimulationResult | undefined>(traffic);
  trafficRef.current = traffic;
  const onToggleTrafficPanelRef = useRef(onToggleTrafficPanel);
  onToggleTrafficPanelRef.current = onToggleTrafficPanel;
  const envLayerRef = useRef<EnvironmentLayerController | null>(null);
  const envRef = useRef<UseEnvironmentDataResult | undefined>(environment);
  envRef.current = environment;
  const envPanelOpenRef = useRef(environmentPanelOpen);
  envPanelOpenRef.current = environmentPanelOpen;
  const onToggleEnvPanelRef = useRef(onToggleEnvironmentPanel);
  onToggleEnvPanelRef.current = onToggleEnvironmentPanel;
  const disasterLayerRef = useRef<DisasterLayerController | null>(null);
  const floodLayerRef = useRef<FloodLayerController | null>(null);
  const fireLayerRef = useRef<FireLayerController | null>(null);
  const earthquakeLayerRef = useRef<EarthquakeLayerController | null>(null);
  const lastFramedFireKeyRef = useRef<string | null>(null);
  const lastFramedEqKeyRef = useRef<string | null>(null);
  const viewportSyncTimerRef = useRef<number | null>(null);
  const lastCenterTileKeyRef = useRef<string | null>(null);
  const lastZoomFarRef = useRef<boolean>(false);
  const activeProviderStateRef = useRef<{
    id: import("@/geography/cityProviders").City3DProviderId;
    status: LiveRenderingTelemetry["providerStatus"];
    coverageStatus: CoverageStatus;
    photorealisticCoverage: "available" | "unavailable" | "not_configured";
    fallbackReason: string | null;
    message: string | null;
    loadedTiles: number;
    tileErrors: number;
  }>({
    id: "osm_extrusion",
    status: "fallback",
    coverageStatus: "procedural_buildings",
    photorealisticCoverage: "not_configured",
    fallbackReason: null,
    message: null,
    loadedTiles: 0,
    tileErrors: 0,
  });
  const metadataRef = useRef<Map<string, FeatureMetadataRecord>>(new Map());
  const selectedRef = useRef<{
    id: string;
    entity?: import("cesium").Entity;
    tileFeature?: import("cesium").Cesium3DTileFeature;
    prevTileColor?: import("cesium").Color;
    isBuilding: boolean;
  } | null>(null);
  const lastMemPollMsRef = useRef<number>(0);
  const areaAbortRef = useRef<AbortController | null>(null);
  const areaDataRef = useRef<AreaDataResponse | null>(null);
  const moveHandlerRef = useRef<import("cesium").ScreenSpaceEventHandler | null>(null);
  const lastLoadedLocationIdRef = useRef<string | null>(null);
  const lastTelemetryMsRef = useRef<number>(0);

  const sceneMetaRef = useRef<SceneMetadataContext>({
    activeProviderLabel: "OSM Procedural 3D",
    terrainProviderLabel: "Ellipsoid (WGS84)",
    imageryProviderLabel: geoConfig.satelliteTileUrl
      ? "Satellite XYZ"
      : "OpenStreetMap Raster",
    tilesetStatus: "fallback (local OSM)",
    providerNote: "Extruded OSM footprints with neutral facades, roof caps & shadows.",
  });

  const onTelemetryChangeRef = useRef(onTelemetryChange);
  onTelemetryChangeRef.current = onTelemetryChange;
  const onAreaLoadedRef = useRef(onAreaLoaded);
  onAreaLoadedRef.current = onAreaLoaded;
  const onViewerStateChangeRef = useRef(onViewerStateChange);
  onViewerStateChangeRef.current = onViewerStateChange;
  const onCameraPersistRef = useRef(onCameraPersist);
  onCameraPersistRef.current = onCameraPersist;
  const initialCameraRef = useRef(initialCamera);
  initialCameraRef.current = initialCamera;
  const locationRef = useRef(location);
  locationRef.current = location;

  const [viewerState, setViewerState] = useState<ViewerState>(
    location ? "loading" : "awaiting_location",
  );
  const [viewerReadyTick, setViewerReadyTick] = useState(0);
  const [viewerError, setViewerError] = useState<string | null>(null);
  const [dataError, setDataError] = useState<string | null>(null);
  const [loadingData, setLoadingData] = useState(false);
  const [layerPanelOpen, setLayerPanelOpen] = useState(() => window.innerWidth >= 1024);
  useEffect(() => {
    if (layersRequest) setLayerPanelOpen(true);
  }, [layersRequest]);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [qualityMode, setQualityMode] = useState<QualityProfile>(
    renderingSettings.qualityProfile,
  );
  const qualityModeRef = useRef<QualityProfile>(renderingSettings.qualityProfile);
  qualityModeRef.current = qualityMode;

  useEffect(() => {
    setQualityMode(renderingSettings.qualityProfile);
  }, [renderingSettings.qualityProfile]);

  const handleChangeQualityMode = useCallback((mode: RenderQualityMode) => {
    const p = QUALITY_PRESETS[mode];
    setQualityMode(mode);
    onUpdateSettingsRef.current?.({
      qualityProfile: mode,
      shadowQuality: p.shadowQuality,
      maximumScreenSpaceError: p.maximumScreenSpaceError,
      proceduralFacadeDetail: p.proceduralFacadeDetail,
    });
  }, []);

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [activePreset, setActivePreset] = useState<CameraPresetId | null>(
    DEFAULT_CAMERA_PRESET,
  );
  const [isTilted3D, setIsTilted3D] = useState(true);
  const [visibility, setVisibility] = useState<Record<LayerId, boolean>>(
    DEFAULT_LAYER_VISIBILITY,
  );
  const [layers, setLayers] = useState<LayerUIState[]>(() =>
    buildInitialLayers(
      DEFAULT_LAYER_VISIBILITY,
      geoConfig.dataConfigured ? "loading" : "unavailable",
      geoConfig.terrainUrl ? "loading" : "ready",
    ),
  );
  const [selectedFeature, setSelectedFeature] = useState<SelectedFeatureInfo | null>(null);
  const [diagnostics, setDiagnostics] = useState<BuildingRenderDiagnostics | null>(null);
  const [webglRenderer, setWebglRenderer] = useState<string | null>(null);
  const [cameraTelemetry, setCameraTelemetry] = useState<{
    altitudeM: number | null;
    pitchDeg: number | null;
    headingDeg: number | null;
  }>({ altitudeM: null, pitchDeg: null, headingDeg: null });
  const [inputTelemetry, setInputTelemetry] = useState<InputTelemetry>({
    wheelEventsReceived: 0,
    lastWheelDelta: null,
    lastInteraction: "none",
  });
  // Pointer moves arrive many times a second; only re-render for them while the panel is open.
  const inputTelemetryRef = useRef(inputTelemetry);
  const diagnosticsOpenRef = useRef(diagnosticsOpen);
  diagnosticsOpenRef.current = diagnosticsOpen;
  useEffect(() => {
    if (diagnosticsOpen) setInputTelemetry(inputTelemetryRef.current);
  }, [diagnosticsOpen]);
  const [areaSummary, setAreaSummary] = useState<{
    areaKm2: number;
    dataOrigin: DataOrigin;
    dbStatus: string | null;
  } | null>(null);
  const [buildingCounts, setBuildingCounts] = useState<Record<string, number>>({});
  const [infraCounts, setInfraCounts] = useState<Record<string, number>>({});
  const [loadedBuildings, setLoadedBuildings] = useState<BuildingFeature[]>([]);
  const [filters, setFilters] = useState<CategoryFilterState>({
    buildingCategories: [],
    infraCategories: [],
  });

  const visibilityRef = useRef(visibility);
  visibilityRef.current = visibility;
  const filtersRef = useRef(filters);
  filtersRef.current = filters;
  const streamMetricsRef = useRef<{
    receivedFromTiles: number;
    uniqueFromTiles: number;
    retainedAfterCap: number;
    cappedByViewport: number;
  }>({
    receivedFromTiles: 0,
    uniqueFromTiles: 0,
    retainedAfterCap: 0,
    cappedByViewport: 0,
  });

  const setState = useCallback((next: ViewerState) => {
    setViewerState(next);
    onViewerStateChangeRef.current?.(next);
  }, []);

  const clearSelection = useCallback(() => {
    const Cesium = cesiumRef.current;
    const prev = selectedRef.current;
    if (prev && Cesium) {
      if (prev.tileFeature) {
        try {
          prev.tileFeature.color = prev.prevTileColor ?? Cesium.Color.WHITE;
        } catch {
          // Ignore if feature's tile was unloaded/destroyed by LOD culling.
        }
      } else {
        const rec = metadataRef.current.get(prev.id);
        if (rec) {
          const baseColor = Cesium.Color.fromCssColorString(rec.defaultColorCss);
          if (prev.isBuilding) {
            const solid = buildingPrimitivesRef.current?.solid;
            if (solid && !solid.isDestroyed()) {
              try {
                const attrs = solid.getGeometryInstanceAttributes(prev.id);
                if (attrs) {
                  attrs.color = Cesium.ColorGeometryInstanceAttribute.toValue(
                    baseColor.withAlpha(rec.alpha),
                  );
                }
              } catch {
                // Ignore if async primitive attributes aren't ready yet.
              }
            }
          } else if (prev.entity) {
            if (rec.isPoint && prev.entity.point) {
              prev.entity.point.color = new Cesium.ConstantProperty(baseColor);
              prev.entity.point.pixelSize = new Cesium.ConstantProperty(9);
            } else if (prev.entity.polyline) {
              prev.entity.polyline.material = new Cesium.ColorMaterialProperty(
                baseColor.withAlpha(rec.alpha),
              );
            } else if (prev.entity.polygon) {
              prev.entity.polygon.material = new Cesium.ColorMaterialProperty(
                baseColor.withAlpha(rec.alpha),
              );
            }
          }
        }
      }
    }
    selectedRef.current = null;
    setSelectedFeature(null);
  }, []);

  const pickAtCanvasXY = useCallback(
    (x: number, y: number, zoomToBuilding = false) => {
      const Cesium = cesiumRef.current;
      const viewer = viewerRef.current;
      if (!Cesium || !viewer || viewer.isDestroyed()) return;

      const winPos = new Cesium.Cartesian2(x, y);
      const picked = viewer.scene.pick(winPos);
      const evacId: unknown = picked?.id?.id;
      if (typeof evacId === "string" && evacId.startsWith("evac:")) {
        selectEvacuationItem(evacId);
        return;
      }
      if (!Cesium.defined(picked)) {
        if (zoomToBuilding) {
          const ground = viewer.camera.pickEllipsoid(winPos, viewer.scene.globe.ellipsoid);
          if (ground && cameraCtrlRef.current) {
            const c = Cesium.Cartographic.fromCartesian(ground);
            const cur = cameraCtrlRef.current.getState();
            cameraCtrlRef.current.flyToTarget(
              Cesium.Math.toDegrees(c.latitude),
              Cesium.Math.toDegrees(c.longitude),
              cur.headingDeg,
              Math.max(cur.pitchDeg, -36),
              Math.max(90, cur.rangeM * 0.45),
              6,
              0.7,
            );
          }
        } else {
          clearSelection();
        }
        return;
      }

      // Handle 3D Tiles 1.0/1.1 feature picking (Re:Earth Buildings, Cesium OSM Buildings, Custom 3D Tiles).
      const isTileFeature =
        picked instanceof Cesium.Cesium3DTileFeature ||
        (typeof picked.getPropertyIds === "function" && typeof picked.getProperty === "function");
      if (isTileFeature) {
        clearSelection();
        const feat = picked as import("cesium").Cesium3DTileFeature;
        let prevColor: import("cesium").Color | undefined;
        try {
          prevColor = feat.color ? Cesium.Color.clone(feat.color) : undefined;
          feat.color = Cesium.Color.fromCssColorString("#2563eb");
        } catch {
          // Non-fatal if tile style prevents direct feature color mutation.
        }
        const propIds: string[] = [];
        try {
          const ids = feat.getPropertyIds();
          if (Array.isArray(ids)) propIds.push(...ids.map(String));
        } catch {
          // Provider does not expose metadata IDs.
        }
        const rawTags: Record<string, unknown> = {};
        const attrs: Record<string, string> = {};
        for (const key of propIds.slice(0, 40)) {
          try {
            const val = feat.getProperty(key);
            if (val !== undefined && val !== null && val !== "") {
              const safeVal = typeof val === "bigint" ? val.toString() : val;
              rawTags[key] = safeVal;
              attrs[key] = typeof safeVal === "object" ? JSON.stringify(safeVal) : String(safeVal);
            }
          } catch {
            // Skip unreadable property.
          }
        }
        const rawName =
          (typeof rawTags["name"] === "string" && rawTags["name"]) ||
          (typeof rawTags["names"] === "string" && rawTags["names"]) ||
          null;
        const rawHeightVal = Number(rawTags["height"] ?? rawTags["render_height"] ?? rawTags["measuredHeight"]);
        const heightM =
          Number.isFinite(rawHeightVal) && rawHeightVal > 0 ? Number(rawHeightVal.toFixed(1)) : undefined;
        const pickedPos = viewer.scene.pickPosition(winPos);
        const coords = pickedPos
          ? (() => {
              const c = Cesium.Cartographic.fromCartesian(pickedPos);
              return { lat: Cesium.Math.toDegrees(c.latitude), lon: Cesium.Math.toDegrees(c.longitude) };
            })()
          : { lat: locationRef.current?.lat ?? 0, lon: locationRef.current?.lon ?? 0 };
        const ap = activeProviderStateRef.current;
        const providerLabel = sceneMetaRef.current.activeProviderLabel;
        if (Object.keys(attrs).length === 0) {
          attrs["Metadata"] = "Unavailable — this 3D Tiles provider exposes no per-building attributes here.";
        }
        const intel = buildBuildingIntelligence({
          provider: providerLabel,
          attribution:
            ap.id === "reearth_buildings"
              ? "Re:Earth Buildings · © OpenStreetMap contributors, Overture Maps (ODbL)"
              : providerLabel,
          buildingId: null,
          osmId: typeof rawTags["osm_id"] === "number" ? rawTags["osm_id"] : null,
          name: rawName,
          coordinates: [coords.lon, coords.lat],
          polygon: null,
          heightM: heightM ?? null,
          heightSource: heightM !== undefined ? "3d_tiles_metadata" : null,
          rawTags,
          areaData: areaDataRef.current,
        });
        const featInfo: SelectedFeatureInfo = {
          id: intel.building_id,
          layer: "buildings",
          category: typeof rawTags["class"] === "string" ? rawTags["class"] : undefined,
          title: intel.name ?? "3D Tile Building",
          subtitle:
            Object.keys(rawTags).length > 0
              ? `Picked from ${providerLabel} (provider metadata)`
              : `No per-building metadata exposed by ${providerLabel}`,
          coordinates: coords,
          heightM: intel.height_m ?? undefined,
          heightQuality: heightM !== undefined ? "estimated" : undefined,
          heightSource: heightM !== undefined ? "3d_tiles_metadata" : undefined,
          source: providerLabel,
          attribution: intel.source_attribution,
          attributes: attrs,
          rawTags,
          intelligence: intel,
        };
        selectedRef.current = {
          id: featInfo.id,
          tileFeature: feat,
          prevTileColor: prevColor,
          isBuilding: true,
        };
        setDiagnostics((d) => (d ? { ...d, pickedCount: d.pickedCount + 1 } : d));
        if (zoomToBuilding && cameraCtrlRef.current) {
          const cur = cameraCtrlRef.current.getState();
          cameraCtrlRef.current.flyToTarget(
            coords.lat,
            coords.lon,
            cur.headingDeg,
            -28,
            150,
            Math.max(8, (heightM ?? 10) * 0.5),
            0.75,
          );
          setActivePreset("street_level");
        }
        setSelectedFeature(featInfo);
        void inspectBuildingApi({
          provider: providerLabel,
          attribution: intel.source_attribution,
          building_id: intel.building_id,
          osm_id: typeof rawTags["osm_id"] === "number" ? rawTags["osm_id"] : null,
          name: intel.name,
          coordinates: [coords.lon, coords.lat],
          height_m: intel.height_m,
          height_source: heightM !== undefined ? "3d_tiles_metadata" : null,
          raw_tags: rawTags,
        }).catch(() => {
          // Local-first: silently ignore if backend is offline.
        });
        return;
      }

      let rawId: string | null = null;
      let entityRef: import("cesium").Entity | undefined;
      if (typeof picked.id === "string") {
        rawId = picked.id.replace(/:(outline|roof|sidewalk|ballast|mk:\d+|parapet:\d+)$/, "");
      } else if (picked.id && typeof picked.id.id === "string") {
        rawId = picked.id.id;
        entityRef = picked.id as import("cesium").Entity;
      }

      // Handle Step 4 Traffic picking (vehicles, congested roads, simulated intersection signals).
      if (rawId && trafficRef.current) {
        if (rawId.startsWith("traffic_vehicle:")) {
          const vid = rawId.slice("traffic_vehicle:".length);
          trafficRef.current.setSelectedVehicleId(vid);
          if (!trafficPanelOpen) onToggleTrafficPanelRef.current?.();
          return;
        }
        if (rawId.startsWith("traffic_edge:")) {
          const eid = rawId.slice("traffic_edge:".length);
          trafficRef.current.setSelectedEdgeId(eid);
          if (!trafficPanelOpen) onToggleTrafficPanelRef.current?.();
          return;
        }
        if (rawId.startsWith("traffic_signal:")) {
          const sid = rawId.slice("traffic_signal:".length);
          trafficRef.current.setSelectedIntersectionId(sid);
          if (!trafficPanelOpen) onToggleTrafficPanelRef.current?.();
          return;
        }
      }

      // Handle Step 5 Environmental station marker picking.
      if (rawId && rawId.startsWith("env_station:") && envRef.current) {
        const sid = rawId.slice("env_station:".length);
        envRef.current.setSelectedStationId(sid);
        if (!envPanelOpenRef.current) onToggleEnvPanelRef.current?.();
        return;
      }

      if (!rawId) {
        if (!zoomToBuilding) clearSelection();
        return;
      }

      const record = metadataRef.current.get(rawId);
      if (!record) {
        if (!zoomToBuilding) clearSelection();
        return;
      }

      clearSelection();
      const highlight = Cesium.Color.fromCssColorString("#2563eb");

      if (record.isBuilding) {
        const solid = buildingPrimitivesRef.current?.solid;
        if (solid && !solid.isDestroyed()) {
          try {
            const attrs = solid.getGeometryInstanceAttributes(rawId);
            if (attrs) {
              attrs.color = Cesium.ColorGeometryInstanceAttribute.toValue(
                highlight.withAlpha(1.0),
              );
            }
          } catch {
            // Ignore while async worker finishes.
          }
        }
        selectedRef.current = { id: rawId, isBuilding: true };
        setDiagnostics((d) => (d ? { ...d, pickedCount: d.pickedCount + 1 } : d));
        const srcBldg = areaDataRef.current?.buildings.find((b) => b.id === rawId);
        const intel = buildBuildingIntelligence({
          provider: srcBldg?.source ?? sceneMetaRef.current.activeProviderLabel,
          attribution: srcBldg?.attribution ?? record.info.attribution,
          buildingId: rawId,
          osmId: srcBldg?.osm_id ?? null,
          name: srcBldg?.name ?? null,
          coordinates: srcBldg
            ? srcBldg.center
            : [record.info.coordinates.lon, record.info.coordinates.lat],
          polygon: srcBldg?.polygon ?? null,
          heightM: srcBldg?.height_m ?? record.info.heightM ?? null,
          heightSource: srcBldg?.height_source ?? record.info.heightSource ?? null,
          levels: srcBldg?.levels ?? record.info.levels ?? null,
          levelsQuality: srcBldg?.levels_quality ?? record.info.levelsQuality ?? null,
          address: srcBldg?.address ?? null,
          buildingType: srcBldg?.building_type ?? null,
          roofInfo: srcBldg?.roof_info ?? {},
          rawTags: srcBldg?.tags ?? record.info.rawTags ?? {},
          areaData: areaDataRef.current,
        });
        void inspectBuildingApi({
          provider: intel.provider,
          attribution: intel.source_attribution,
          building_id: intel.building_id,
          osm_id: srcBldg?.osm_id ?? null,
          name: intel.name,
          coordinates: intel.coordinates,
          polygon: srcBldg?.polygon ?? null,
          height_m: intel.height_m,
          height_source: srcBldg?.height_source ?? null,
          height_quality: srcBldg?.height_quality ?? null,
          levels: srcBldg?.levels ?? null,
          levels_quality: srcBldg?.levels_quality ?? null,
          address: srcBldg?.address ?? null,
          building_type: srcBldg?.building_type ?? null,
          roof_info: srcBldg?.roof_info ?? {},
          raw_tags: intel.raw_tags,
        }).catch(() => {
          // Local-first: silently ignore if backend is offline.
        });
        if (zoomToBuilding && cameraCtrlRef.current) {
          const cur = cameraCtrlRef.current.getState();
          cameraCtrlRef.current.flyToTarget(
            record.info.coordinates.lat,
            record.info.coordinates.lon,
            cur.headingDeg,
            -28,
            135,
            Math.max(6, (record.info.heightM ?? 6) * 0.5),
            0.75,
          );
          setActivePreset("street_level");
        }
        setSelectedFeature({ ...record.info, intelligence: intel });
        return;
      } else if (entityRef) {
        if (record.isPoint && entityRef.point) {
          entityRef.point.color = new Cesium.ConstantProperty(highlight);
          entityRef.point.pixelSize = new Cesium.ConstantProperty(12);
        } else if (entityRef.polyline) {
          entityRef.polyline.material = new Cesium.ColorMaterialProperty(highlight);
        } else if (entityRef.polygon) {
          entityRef.polygon.material = new Cesium.ColorMaterialProperty(
            highlight.withAlpha(0.82),
          );
        }
        selectedRef.current = { id: rawId, entity: entityRef, isBuilding: false };
      }

      setSelectedFeature(record.info);
    },
    [clearSelection],
  );

  const applyPopulate = useCallback(
    (data: AreaDataResponse, activeFilters: CategoryFilterState, preserveSelection = false) => {
      const Cesium = cesiumRef.current;
      const viewer = viewerRef.current;
      const sources = sourcesRef.current;
      if (!Cesium || !viewer || viewer.isDestroyed() || !sources) return;
      const prevSelected = preserveSelection ? selectedRef.current : null;
      if (!preserveSelection) {
        clearSelection();
      }
      const rs = renderingSettingsRef.current;
      const enableShadows = rs.shadowQuality !== "off" && qualityModeRef.current !== "performance";
      const ap = activeProviderStateRef.current;
      const hideProceduralBuildings =
        ap.id === "google_3d_tiles" ||
        ap.id === "cesium_osm_buildings" ||
        ap.id === "reearth_buildings" ||
        ap.id === "custom_3d_tiles";
      const result = populateSceneLayers(
        Cesium,
        viewer,
        sources,
        buildingPrimitivesRef.current,
        data,
        hideProceduralBuildings
          ? { ...visibilityRef.current, buildings: false }
          : visibilityRef.current,
        activeFilters,
        sceneMetaRef.current,
        enableShadows,
        rs.proceduralFacadeDetail,
        renderingSettingsRef.current.terrainEnabled && terrariumRef.current
          ? (la, lo) => terrariumRef.current?.sampleCachedHeight(la, lo) ?? 0
          : undefined,
        hideProceduralBuildings,
        rs.roadDetailLevel ?? "standard",
        rs.roadMarkingsEnabled ?? true,
      );
      const tsActive = externalTilesetRef.current && !externalTilesetRef.current.isDestroyed();
      const tsBytes = tsActive ? externalTilesetRef.current?.totalMemoryUsageInBytes ?? 0 : 0;
      const isExternalActive = hideProceduralBuildings;
      const estVramMb = isExternalActive
        ? tsBytes > 0
          ? Math.round(tsBytes / (1024 * 1024))
          : null
        : Math.round(result.diagnostics.addedToScene * 0.014 + (enableShadows ? 16 : 0));
      if (isExternalActive) {
        result.diagnostics.renderMode = "3d_tiles";
        result.diagnostics.externalTilesetActive = true;
        result.diagnostics.renderedCountAvailable = false;
        result.diagnostics.proceduralSuppressed = true;
        result.diagnostics.metadataBuildings = data.buildings.length;
        result.diagnostics.coverageStatus = COVERAGE_STATUS_LABELS[ap.coverageStatus];
        result.diagnostics.addedToScene = 0;
        result.diagnostics.visible = 0;
        result.diagnostics.realHeight = 0;
        result.diagnostics.estimatedHeight = 0;
      }
      result.diagnostics.photorealisticCoverage = ap.photorealisticCoverage;
      result.diagnostics.fallbackReason = ap.fallbackReason;
      result.diagnostics.loadedTiles = ap.loadedTiles;
      result.diagnostics.tileErrors = ap.tileErrors;
      result.diagnostics.estimatedVramMb = estVramMb;
      const sm = streamMetricsRef.current;
      result.diagnostics.receivedFromTiles =
        sm.receivedFromTiles > 0 ? sm.receivedFromTiles : data.buildings.length;
      result.diagnostics.uniqueFromTiles =
        sm.uniqueFromTiles > 0 ? sm.uniqueFromTiles : data.buildings.length;
      result.diagnostics.retainedAfterCap = data.buildings.length;
      result.diagnostics.hiddenByCapOrFilter = isExternalActive
        ? Math.max(0, result.diagnostics.receivedFromTiles)
        : Math.max(
            0,
            result.diagnostics.receivedFromTiles - result.diagnostics.visible,
          );
      buildingPrimitivesRef.current = result.primitiveGroup;
      metadataRef.current = result.metadata;
      if (preserveSelection && prevSelected) {
        const stillExists =
          Boolean(prevSelected.tileFeature) ||
          (prevSelected.isBuilding && result.metadata.has(prevSelected.id));
        if (!stillExists) {
          clearSelection();
        } else if (prevSelected.isBuilding && !prevSelected.tileFeature) {
          const solidNew = result.primitiveGroup.solid;
          if (solidNew && !solidNew.isDestroyed()) {
            try {
              const attrs = solidNew.getGeometryInstanceAttributes(prevSelected.id);
              if (attrs) {
                attrs.color = Cesium.ColorGeometryInstanceAttribute.toValue(
                  Cesium.Color.fromCssColorString("#2563eb").withAlpha(1.0),
                );
              }
            } catch {
              // Async primitive may finish on next poll.
            }
          }
        }
      }
      setDiagnostics(result.diagnostics);

      const solid = result.primitiveGroup.solid;
      if (solid && !solid.ready) {
        const poll = window.setInterval(() => {
          if (viewer.isDestroyed() || solid.isDestroyed()) {
            window.clearInterval(poll);
            return;
          }
          if (solid.ready) {
            window.clearInterval(poll);
            setDiagnostics((prev) =>
              prev ? { ...prev, primitivesReady: true } : prev,
            );
          }
        }, 120);
      }

      setLayers((prev) =>
        prev.map((l) => {
          const meta = data.layers.find((m) => m.id === l.id);
          if (!meta) return l;
          if (l.id === "buildings" && isExternalActive) {
            return {
              ...l,
              status: "ready",
              featureCount: 0,
              countLabel: "—",
              quality: "estimated",
              source: sceneMetaRef.current.activeProviderLabel,
              attribution: meta.attribution,
              note: `Active 3D Tiles provider (${sceneMetaRef.current.activeProviderLabel}) does not expose a unique building count. ${data.buildings.length} OpenFreeMap building footprints kept off-scene to prevent duplicates.`,
            };
          }
          return {
            ...l,
            status: meta.available ? "ready" : "empty",
            featureCount: result.counts[l.id] ?? meta.feature_count,
            countLabel: null,
            quality: meta.quality,
            source: meta.source,
            attribution: meta.attribution,
            note: meta.note,
          };
        }),
      );
    },
    [clearSelection],
  );

  useEffect(() => {
    if (
      areaDataRef.current &&
      cesiumRef.current &&
      viewerRef.current &&
      sourcesRef.current
    ) {
      applyPopulate(areaDataRef.current, filters);
    }
  }, [filters, applyPopulate]);

  // Re-populate facade shader and road surfaces live when user changes detail settings.
  useEffect(() => {
    if (
      areaDataRef.current &&
      cesiumRef.current &&
      viewerRef.current &&
      !viewerRef.current.isDestroyed() &&
      sourcesRef.current
    ) {
      applyPopulate(areaDataRef.current, filtersRef.current, true);
    }
  }, [
    renderingSettings.proceduralFacadeDetail,
    renderingSettings.roadDetailLevel,
    renderingSettings.roadMarkingsEnabled,
    applyPopulate,
  ]);

  // Apply Quality / Balanced / Performance settings, anisotropic filtering, AA, and tile LOD live.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium) return;
    const preset = QUALITY_PRESETS[qualityMode];
    const enableShadows = renderingSettings.shadowQuality !== "off" && qualityMode !== "performance";
    viewer.shadows = enableShadows;
    viewer.scene.shadowMap.softShadows =
      enableShadows && renderingSettings.shadowQuality === "soft";
    viewer.scene.shadowMap.size = preset.shadowMapSize;
    viewer.scene.postProcessStages.fxaa.enabled = preset.fxaaEnabled;
    viewer.scene.globe.maximumScreenSpaceError = preset.globeSse;
    viewer.resolutionScale = Math.min(window.devicePixelRatio || 1, preset.maxDpr);

    // Apply anisotropic texture filtering clamped safely to hardware capability.
    try {
      const gl = viewer.scene.canvas.getContext("webgl2") || viewer.scene.canvas.getContext("webgl");
      const ext = gl?.getExtension("EXT_texture_filter_anisotropic") ||
        gl?.getExtension("WEBKIT_EXT_texture_filter_anisotropic");
      if (gl && ext) {
        const hwMax = Number(gl.getParameter(ext.MAX_TEXTURE_MAX_ANISOTROPY_EXT)) || 1;
        const chosen = Math.max(1, Math.min(hwMax, preset.targetAnisotropy));
        const globeWithAniso = viewer.scene.globe as unknown as { tileCacheSize?: number };
        if (typeof globeWithAniso.tileCacheSize === "number") {
          globeWithAniso.tileCacheSize =
            qualityMode === "quality" ? 280 : qualityMode === "balanced" ? 220 : 100;
        }
        if (imageryLayerRef.current) {
          imageryLayerRef.current.minificationFilter = Cesium.TextureMinificationFilter.LINEAR;
          imageryLayerRef.current.magnificationFilter = Cesium.TextureMagnificationFilter.LINEAR;
        }
        void chosen;
      }
    } catch {
      // Ignore anisotropy query failures on restricted contexts.
    }

    if (externalTilesetRef.current && !externalTilesetRef.current.isDestroyed()) {
      externalTilesetRef.current.maximumScreenSpaceError =
        renderingSettings.maximumScreenSpaceError;
      externalTilesetRef.current.cacheBytes = preset.tileCacheMb * 1024 * 1024;
      externalTilesetRef.current.dynamicScreenSpaceError = true;
    }

    const mode = enableShadows ? Cesium.ShadowMode.ENABLED : Cesium.ShadowMode.DISABLED;
    const grp = buildingPrimitivesRef.current;
    if (grp?.solid && !grp.solid.isDestroyed()) grp.solid.shadows = mode;
    if (grp?.roofs && !grp.roofs.isDestroyed()) grp.roofs.shadows = Cesium.ShadowMode.DISABLED;
  }, [
    qualityMode,
    renderingSettings.qualityProfile,
    renderingSettings.shadowQuality,
    renderingSettings.maximumScreenSpaceError,
  ]);

  // Swap imagery style (Satellite Esri World Imagery <-> OpenStreetMap Raster) live without destroying viewer.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium) return;

    let nextProvider: import("cesium").ImageryProvider;
    let nextLabel: string;
    if (geoConfig.satelliteTileUrl) {
      nextProvider = new Cesium.UrlTemplateImageryProvider({
        url: geoConfig.satelliteTileUrl,
        credit: geoConfig.satelliteAttribution || "Licensed Satellite Imagery",
      });
      nextLabel = "Satellite XYZ";
    } else if (renderingSettings.imageryStyle === "osm") {
      nextProvider = new Cesium.OpenStreetMapImageryProvider({
        url: geoConfig.osmTileUrl || "https://tile.openstreetmap.org/",
        credit: geoConfig.osmAttribution,
      });
      nextLabel = "OpenStreetMap Raster";
    } else {
      nextProvider = new Cesium.UrlTemplateImageryProvider({
        url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        maximumLevel: 19,
        credit: "Tiles © Esri — Esri, Maxar, Earthstar Geographics, GIS User Community",
      });
      nextLabel = "Esri World Imagery";
    }

    if (imageryLayerRef.current) {
      viewer.imageryLayers.remove(imageryLayerRef.current, true);
    }
    const swapAniso = QUALITY_PRESETS[qualityModeRef.current].targetAnisotropy;
    const layer = new Cesium.ImageryLayer(nextProvider, {
      maximumAnisotropy: swapAniso,
    });
    layer.contrast = 1.07;
    layer.saturation = 0.90;
    layer.brightness = 0.97;
    viewer.imageryLayers.add(layer, 0);
    layer.show = visibilityRef.current.imagery;
    imageryLayerRef.current = layer;
    sceneMetaRef.current.imageryProviderLabel = nextLabel;
    setLayers((prev) =>
      prev.map((l) => (l.id === "imagery" ? { ...l, source: nextLabel, status: "ready" } : l)),
    );
  }, [renderingSettings.imageryStyle, geoConfig.osmAttribution, geoConfig.osmTileUrl, geoConfig.satelliteAttribution, geoConfig.satelliteTileUrl]);

  const loadGlobalViewportTiles = useCallback(
    async (lat: number, lon: number, rangeM: number, options?: { forceRefresh?: boolean }) => {
      const Cesium = cesiumRef.current;
      const sources = sourcesRef.current;
      if (!Cesium || !sources) return;
      if (activeProviderStateRef.current.id === "google_3d_tiles") return;

      const presetInit = QUALITY_PRESETS[renderingSettingsRef.current.qualityProfile];
      const maxPerTile = presetInit.maxBuildingsPerTile;
      if (options?.forceRefresh) {
        streamerRef.current.clearCache();
      }

      setLoadingData(true);
      setDataError(null);

      // Ensure real global DEM elevation for this viewport is cached before grounding buildings.
      if (renderingSettingsRef.current.terrainEnabled && terrariumRef.current) {
        try {
          await terrariumRef.current.sampleHeightAsync(lat, lon);
        } catch {
          // Graceful ellipsoid fallback if DEM unavailable.
        }
      }

      const streamRes = await streamerRef.current.syncViewport(
        lat,
        lon,
        rangeM,
        maxPerTile,
        (partial) => {
          if (!partial.merged) return;
          streamMetricsRef.current = {
            receivedFromTiles: partial.receivedBuildings,
            uniqueFromTiles: partial.uniqueBuildings,
            retainedAfterCap: partial.retainedBuildings,
            cappedByViewport: partial.cappedBuildings,
          };
          areaDataRef.current = partial.merged;
          setBuildingCounts(partial.merged.building_category_counts ?? {});
          setInfraCounts(partial.merged.infrastructure_category_counts ?? {});
          setLoadedBuildings(partial.merged.buildings ?? []);
          setAreaSummary({
            areaKm2: partial.merged.area_km2,
            dataOrigin: partial.merged.data_origin,
            dbStatus: null,
          });
          const apId = activeProviderStateRef.current.id;
          const isExtStreaming =
            apId === "google_3d_tiles" ||
            apId === "cesium_osm_buildings" ||
            apId === "reearth_buildings" ||
            apId === "custom_3d_tiles";
          if (!isExtStreaming) {
            activeProviderStateRef.current.loadedTiles = partial.loadedTiles;
            activeProviderStateRef.current.tileErrors = partial.failedTiles;
            activeProviderStateRef.current.coverageStatus = partial.coverageStatus;
            sceneMetaRef.current.coverageStatus = COVERAGE_STATUS_LABELS[partial.coverageStatus];
          } else {
            sceneMetaRef.current.coverageStatus =
              COVERAGE_STATUS_LABELS[activeProviderStateRef.current.coverageStatus];
          }
          applyPopulate(partial.merged, filtersRef.current, true);
        },
      );

      if (!streamRes) return; // Stale viewport discarded cleanly!
      setLoadingData(false);
      const apIdAfter: string = activeProviderStateRef.current.id;
      const isExtAfter =
        apIdAfter === "google_3d_tiles" ||
        apIdAfter === "cesium_osm_buildings" ||
        apIdAfter === "reearth_buildings" ||
        apIdAfter === "custom_3d_tiles";
      if (!isExtAfter) {
        activeProviderStateRef.current.loadedTiles = streamRes.loadedTiles;
        activeProviderStateRef.current.tileErrors = streamRes.failedTiles;
        activeProviderStateRef.current.coverageStatus = streamRes.coverageStatus;
        sceneMetaRef.current.coverageStatus = COVERAGE_STATUS_LABELS[streamRes.coverageStatus];
      } else {
        sceneMetaRef.current.coverageStatus =
          COVERAGE_STATUS_LABELS[activeProviderStateRef.current.coverageStatus];
      }

      if (streamRes.merged) {
        streamMetricsRef.current = {
          receivedFromTiles: streamRes.receivedBuildings,
          uniqueFromTiles: streamRes.uniqueBuildings,
          retainedAfterCap: streamRes.retainedBuildings,
          cappedByViewport: streamRes.cappedBuildings,
        };
        areaDataRef.current = streamRes.merged;
        setBuildingCounts(streamRes.merged.building_category_counts ?? {});
        setInfraCounts(streamRes.merged.infrastructure_category_counts ?? {});
        setLoadedBuildings(streamRes.merged.buildings ?? []);
        setAreaSummary({
          areaKm2: streamRes.merged.area_km2,
          dataOrigin: streamRes.merged.data_origin,
          dbStatus: null,
        });
        applyPopulate(streamRes.merged, filtersRef.current, true);
        onAreaLoadedRef.current?.(streamRes.merged, null);
      } else if (streamRes.coverageStatus === "unavailable" && streamRes.lastError) {
        // Only fall back to Overpass if OpenFreeMap global tiles failed completely.
        setDataError(streamRes.lastError);
        setLayers((prev) =>
          prev.map((l) =>
            l.id === "imagery" || l.id === "terrain"
              ? l
              : { ...l, status: "unavailable", featureCount: 0, note: streamRes.lastError },
          ),
        );
      } else {
        // Rural / ocean / zoomed-out globe view: clear buildings honestly without inventing any.
        areaDataRef.current = null;
        streamMetricsRef.current = {
          receivedFromTiles: 0,
          uniqueFromTiles: 0,
          retainedAfterCap: 0,
          cappedByViewport: 0,
        };
        disposeBuildingPrimitives(viewerRef.current, buildingPrimitivesRef.current);
        buildingPrimitivesRef.current = null;
        setBuildingCounts({});
        setInfraCounts({});
        setLoadedBuildings([]);
        setAreaSummary({
          areaKm2: 0,
          dataOrigin: "live",
          dbStatus: null,
        });
        const activeId: string = activeProviderStateRef.current.id;
        const isExtOnEmpty =
          activeId === "google_3d_tiles" ||
          activeId === "cesium_osm_buildings" ||
          activeId === "reearth_buildings" ||
          activeId === "custom_3d_tiles";
        const tsOnEmpty = externalTilesetRef.current && !externalTilesetRef.current.isDestroyed();
        const tsBytesOnEmpty = tsOnEmpty ? externalTilesetRef.current?.totalMemoryUsageInBytes ?? 0 : 0;
        setDiagnostics({
          activeProvider: sceneMetaRef.current.activeProviderLabel,
          terrainProvider: sceneMetaRef.current.terrainProviderLabel,
          imageryProvider: sceneMetaRef.current.imageryProviderLabel,
          tilesetStatus: `${activeProviderStateRef.current.loadedTiles} tiles`,
          coverageStatus: COVERAGE_STATUS_LABELS[activeProviderStateRef.current.coverageStatus],
          renderMode: isExtOnEmpty ? "3d_tiles" : "none",
          externalTilesetActive: isExtOnEmpty,
          renderedCountAvailable: !isExtOnEmpty,
          metadataBuildings: 0,
          proceduralSuppressed: isExtOnEmpty,
          buildingCountNote: isExtOnEmpty
            ? "Active 3D Tiles provider does not expose a unique building count."
            : null,
          loadedTiles: activeProviderStateRef.current.loadedTiles,
          tileErrors: activeProviderStateRef.current.tileErrors,
          estimatedVramMb: isExtOnEmpty
            ? tsBytesOnEmpty > 0
              ? Math.round(tsBytesOnEmpty / (1024 * 1024))
              : null
            : 0,
          received: 0,
          validGeometry: 0,
          converted: 0,
          primitivesCreated: 0,
          primitivesReady: true,
          addedToScene: 0,
          visible: 0,
          pickedCount: 0,
          rejected: 0,
          rejectionReasons: {},
          realHeight: 0,
          estimatedHeight: 0,
          providerNote: isExtOnEmpty
            ? sceneMetaRef.current.providerNote
            : "No mapped buildings in this viewport — showing real terrain & imagery.",
        });
        setLayers((prev) =>
          prev.map((l) =>
            l.id === "imagery" || l.id === "terrain"
              ? l
              : { ...l, status: "empty", featureCount: 0, note: "No mapped features in viewport." },
          ),
        );
      }
    },
    [applyPopulate],
  );

  // Suppress unused warning on legacy Overpass loaders kept available for explicit fallback/PostGIS sync.
  void fetchAreaData;
  void refreshAreaData;
  void computeSafeBBox;

  const hasLocation = Boolean(location);

  useEffect(() => {
    if (!hasLocation) {
      setState("awaiting_location");
      return;
    }
    if (viewerRef.current && !viewerRef.current.isDestroyed()) {
      return;
    }

    let cancelled = false;

    async function initViewer() {
      const container = cesiumContainerRef.current;
      if (!container) return;

      setState("loading");
      setViewerError(null);

      try {
        const Cesium = await import("cesium");
        await import("cesium/Build/Cesium/Widgets/widgets.css");
        if (cancelled) return;
        cesiumRef.current = Cesium;

        Cesium.Ion.defaultAccessToken = cityProviders.cesiumIonToken ?? "";

        const initPreset = QUALITY_PRESETS[renderingSettingsRef.current.qualityProfile];
        const anisoOpts = { maximumAnisotropy: initPreset.targetAnisotropy };
        let imageryLayer: import("cesium").ImageryLayer | undefined;
        let imageryStatus: LayerLoadStatus = "unavailable";
        let imageryLabel = "Unconfigured";
        try {
          if (geoConfig.satelliteTileUrl) {
            const sat = new Cesium.UrlTemplateImageryProvider({
              url: geoConfig.satelliteTileUrl,
              credit: geoConfig.satelliteAttribution || "Licensed Satellite Imagery",
            });
            imageryLayer = new Cesium.ImageryLayer(sat, anisoOpts);
            imageryStatus = "ready";
            imageryLabel = "Satellite XYZ";
          } else if (renderingSettingsRef.current.imageryStyle === "osm") {
            const osm = new Cesium.OpenStreetMapImageryProvider({
              url: geoConfig.osmTileUrl || "https://tile.openstreetmap.org/",
              credit: geoConfig.osmAttribution,
            });
            imageryLayer = new Cesium.ImageryLayer(osm, anisoOpts);
            imageryStatus = "ready";
            imageryLabel = "OpenStreetMap Raster";
          } else {
            const esri = new Cesium.UrlTemplateImageryProvider({
              url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
              maximumLevel: 19,
              credit: "Tiles © Esri — Esri, Maxar, Earthstar Geographics, GIS User Community",
            });
            imageryLayer = new Cesium.ImageryLayer(esri, anisoOpts);
            imageryStatus = "ready";
            imageryLabel = "Esri World Imagery";
          }
        } catch {
          imageryStatus = "error";
        }

        const viewer = new Cesium.Viewer(container, {
          baseLayer: imageryLayer ?? false,
          terrainProvider: new Cesium.EllipsoidTerrainProvider(),
          animation: false,
          baseLayerPicker: false,
          fullscreenButton: false,
          geocoder: false,
          homeButton: false,
          infoBox: false,
          sceneModePicker: false,
          selectionIndicator: false,
          timeline: false,
          navigationHelpButton: false,
          scene3DOnly: true,
          shadows: qualityModeRef.current !== "performance",
          terrainShadows: Cesium.ShadowMode.RECEIVE_ONLY,
          requestRenderMode: false,
        });

        // Quality / Balanced / Performance tuning for 8 GB VRAM / 16 GB RAM.
        viewer.scene.shadowMap.size = initPreset.shadowMapSize;
        viewer.scene.shadowMap.softShadows =
          qualityModeRef.current !== "performance" &&
          renderingSettingsRef.current.shadowQuality === "soft";
        viewer.scene.shadowMap.normalOffset = true;
        viewer.scene.shadowMap.darkness = 0.42;
        viewer.scene.shadowMap.maximumDistance = 1600;
        viewer.scene.postProcessStages.fxaa.enabled = initPreset.fxaaEnabled;
        viewer.scene.globe.maximumScreenSpaceError = initPreset.globeSse;
        viewer.resolutionScale = Math.min(window.devicePixelRatio || 1, initPreset.maxDpr);

        // Subtle atmospheric depth fog toward horizon.
        viewer.scene.fog.enabled = true;
        viewer.scene.fog.density = 0.00028;

        viewer.scene.globe.depthTestAgainstTerrain = false;
        viewer.scene.globe.enableLighting = false;
        viewer.scene.globe.preloadAncestors = true;
        viewer.scene.globe.preloadSiblings = false;
        viewer.scene.globe.loadingDescendantLimit = 24;
        viewer.scene.globe.tileCacheSize =
          qualityModeRef.current === "quality" ? 280 : qualityModeRef.current === "balanced" ? 220 : 100;
        viewer.scene.backgroundColor = Cesium.Color.fromCssColorString("#dbeafe");
        viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString("#cbd5e1");

        // Balance per-server HTTP concurrency so 3D Tiles streaming cannot starve ground imagery.
        Cesium.RequestScheduler.requestsByServer["server.arcgisonline.com:443"] = 12;
        Cesium.RequestScheduler.requestsByServer["tile.openstreetmap.org:443"] = 4;
        Cesium.RequestScheduler.requestsByServer["buildings.reearth.land:443"] = 6;
        Cesium.RequestScheduler.requestsByServer["s3.amazonaws.com:443"] = 4;

        const rendererStr = getWebGLRendererString(viewer);
        setWebglRenderer(rendererStr);

        viewer.scene.renderError.addEventListener((_scene, err) => {
          const msg = err instanceof Error ? err.message : String(err);
          setViewerError(`Cesium render error: ${msg}`);
        });

        imageryLayerRef.current = imageryLayer ?? null;
        if (imageryLayer) {
          imageryLayer.show = visibilityRef.current.imagery;
          imageryLayer.contrast = 1.07;
          imageryLayer.saturation = 0.90;
          imageryLayer.brightness = 0.97;
        }

        // Global terrain provider priority:
        // 1. Custom quantized-mesh -> 2. Cesium World Terrain -> 3. AWS Terrarium Global DEM (keyless!) -> 4. Ellipsoid
        let terrainStatus: LayerLoadStatus = "ready";
        let terrainLabel = "Ellipsoid (WGS84)";
        let terrainNote = "WGS84 ellipsoid baseline (offline fallback).";
        if (!renderingSettingsRef.current.terrainEnabled) {
          terrainNote = "3D terrain disabled in Settings — using flat WGS84 ellipsoid.";
        } else if (geoConfig.terrainUrl) {
          try {
            const terrain = await Cesium.CesiumTerrainProvider.fromUrl(
              geoConfig.terrainUrl,
            );
            if (!cancelled && !viewer.isDestroyed()) {
              viewer.terrainProvider = terrain;
              terrainLabel = "Quantized-Mesh Terrain";
              terrainNote = "Configured remote terrain tiles active.";
            }
          } catch {
            terrainStatus = "unavailable";
            terrainNote = "Configured terrain unavailable — using ellipsoid fallback.";
          }
        } else if (cityProvidersRef.current.cesiumIonToken) {
          try {
            const worldTerrain = await Cesium.createWorldTerrainAsync();
            if (!cancelled && !viewer.isDestroyed()) {
              viewer.terrainProvider = worldTerrain;
              terrainLabel = "Cesium World Terrain";
              terrainNote = "Global elevation tiles via Cesium ion.";
            }
          } catch {
            terrainStatus = "unavailable";
            terrainNote = "Cesium World Terrain unavailable — using ellipsoid fallback.";
          }
        } else {
          try {
            const terrarium = createTerrariumTerrainProvider(Cesium);
            terrariumRef.current = terrarium;
            viewer.terrainProvider = terrarium.provider;
            terrainLabel = "AWS Terrarium DEM";
            terrainNote = "Free global elevation tiles (SRTM, USGS, ASTER).";
          } catch {
            terrainStatus = "unavailable";
            terrainNote = "Global DEM unavailable — using ellipsoid fallback.";
          }
        }

        // Automatic priority 3D city provider selection:
        // 1. Google Photorealistic 3D Tiles -> 2. Cesium OSM Buildings -> 3. Custom 3D Tiles -> 4. Local glTF -> 5. OpenFreeMap Global Streaming
        let activeProviderLabel = "OpenFreeMap Global 3D";
        let tilesetStatus = "streaming z=14 tiles";
        let providerNote: string | null =
          cityProvidersRef.current.fallbackReason ??
          "Streaming global OSM footprints, heights & setbacks (not photogrammetry).";
        const defaultFallbackReason =
          cityProvidersRef.current.fallbackReason ??
          "No Google Maps API key or Cesium ion token configured — using OpenFreeMap Global 3D.";
        activeProviderStateRef.current = {
          id: "osm_extrusion",
          status: "fallback",
          coverageStatus: "procedural_buildings",
          photorealisticCoverage: "not_configured",
          fallbackReason: defaultFallbackReason,
          message: providerNote,
          loadedTiles: 0,
          tileErrors: 0,
        };

        const activeCp = cityProvidersRef.current;
        const maxSSE = renderingSettingsRef.current.maximumScreenSpaceError;
        const tileCacheBytes = initPreset.tileCacheMb * 1024 * 1024;

        const refreshLiveTilesetDiagnostics = (force = false) => {
          const now = performance.now();
          if (!force && now - lastMemPollMsRef.current < 350) return;
          lastMemPollMsRef.current = now;
          const ts = externalTilesetRef.current;
          const ap = activeProviderStateRef.current;
          const isExternal =
            ap.id === "google_3d_tiles" ||
            ap.id === "cesium_osm_buildings" ||
            ap.id === "reearth_buildings" ||
            ap.id === "custom_3d_tiles";
          if (!isExternal) return;
          const bytes = ts && !ts.isDestroyed() ? ts.totalMemoryUsageInBytes ?? 0 : 0;
          const memMb = bytes > 0 ? Math.round(bytes / (1024 * 1024)) : null;
          setDiagnostics((prev) =>
            prev
              ? {
                  ...prev,
                  loadedTiles: ap.loadedTiles,
                  tileErrors: ap.tileErrors,
                  estimatedVramMb: memMb,
                  tilesetStatus: `${ap.loadedTiles} tiles loaded`,
                }
              : prev,
          );
        };

        const wireTilesetTelemetry = (ts: import("cesium").Cesium3DTileset) => {
          ts.maximumScreenSpaceError = maxSSE;
          ts.cacheBytes = tileCacheBytes;
          ts.preloadWhenHidden = false;
          ts.preloadFlightDestinations = false;
          ts.loadSiblings = false;
          ts.cullRequestsWhileMoving = true;
          ts.cullRequestsWhileMovingMultiplier = 10.0;
          ts.foveatedScreenSpaceError = true;
          ts.foveatedConeSize = 0.2;
          ts.foveatedMinimumScreenSpaceErrorRelaxation = 0.0;
          ts.foveatedTimeDelay = 0.15;
          ts.dynamicScreenSpaceError = true;
          ts.dynamicScreenSpaceErrorDensity = 0.00278;
          ts.dynamicScreenSpaceErrorFactor = 4.0;
          ts.skipLevelOfDetail = true;
          ts.baseScreenSpaceError = 1024;
          ts.skipScreenSpaceErrorFactor = 16;
          ts.skipLevels = 1;
          ts.tileLoad.addEventListener(() => {
            activeProviderStateRef.current.loadedTiles += 1;
            refreshLiveTilesetDiagnostics(false);
          });
          ts.allTilesLoaded.addEventListener(() => {
            refreshLiveTilesetDiagnostics(true);
          });
          ts.tileFailed.addEventListener((evt: { message?: string }) => {
            activeProviderStateRef.current.tileErrors += 1;
            const msg = String(evt?.message ?? "");
            if (/429|quota|rate.?limit/i.test(msg)) {
              activeProviderStateRef.current.status = "quota_exceeded";
              activeProviderStateRef.current.photorealisticCoverage = "unavailable";
              activeProviderStateRef.current.fallbackReason = "Provider quota limit reached (HTTP 429).";
              activeProviderStateRef.current.message = activeProviderStateRef.current.fallbackReason;
            }
            refreshLiveTilesetDiagnostics(true);
          });
        };

        if (
          activeCp.selected === "google_3d_tiles" &&
          (activeCp.googleApiKey || activeCp.googleViaIon)
        ) {
          try {
            tilesetStatus = "loading";
            // Recommended Google Maps Platform concurrency setting for smooth streaming.
            Cesium.RequestScheduler.requestsByServer["tile.googleapis.com:443"] = 18;
            const apiOptions = activeCp.googleApiKey
              ? { key: activeCp.googleApiKey, onlyUsingWithGoogleGeocoder: true as const }
              : { onlyUsingWithGoogleGeocoder: true as const };
            const tileset = await Cesium.createGooglePhotorealistic3DTileset(
              apiOptions,
              { showCreditsOnScreen: true },
            );
            if (!cancelled && !viewer.isDestroyed()) {
              wireTilesetTelemetry(tileset);
              viewer.scene.primitives.add(tileset);
              viewer.scene.globe.show = false;
              externalTilesetRef.current = tileset;
              activeProviderLabel = "Google Photorealistic 3D";
              tilesetStatus = "loaded";
              providerNote = "Google Photorealistic 3D Tiles active (procedural buildings hidden to prevent duplicates).";
              activeProviderStateRef.current = {
                id: "google_3d_tiles",
                status: "active",
                coverageStatus: "photogrammetric_3d",
                photorealisticCoverage: "available",
                fallbackReason: null,
                message: providerNote,
                loadedTiles: 0,
                tileErrors: 0,
              };
            }
          } catch (err) {
            const errMsg = err instanceof Error ? err.message : String(err);
            const isQuota = /429|quota/i.test(errMsg);
            tilesetStatus = isQuota ? "quota exceeded (OSM fallback)" : "unavailable (OSM fallback)";
            providerNote = isQuota
              ? "Google 3D Tiles quota exceeded — using OpenFreeMap procedural fallback."
              : "Google 3D Tiles failed (check key/billing/referrer restriction) — using OpenFreeMap procedural fallback.";
            activeProviderStateRef.current = {
              id: "osm_extrusion",
              status: isQuota ? "quota_exceeded" : "error",
              coverageStatus: "procedural_buildings",
              photorealisticCoverage: "unavailable",
              fallbackReason: providerNote,
              message: providerNote,
              loadedTiles: 0,
              tileErrors: 1,
            };
          }
        } else if (
          activeCp.selected === "cesium_osm_buildings" &&
          activeCp.cesiumIonToken
        ) {
          try {
            tilesetStatus = "loading";
            const osmTileset = await Cesium.createOsmBuildingsAsync();
            if (!cancelled && !viewer.isDestroyed()) {
              wireTilesetTelemetry(osmTileset);
              viewer.scene.primitives.add(osmTileset);
              externalTilesetRef.current = osmTileset;
              activeProviderLabel = "Cesium OSM Buildings";
              tilesetStatus = "loaded";
              providerNote = "Cesium ion OSM Buildings 3D Tiles active (procedural buildings hidden to prevent duplicates).";
              activeProviderStateRef.current = {
                id: "cesium_osm_buildings",
                status: "active",
                coverageStatus: "detailed_3d_tiles",
                photorealisticCoverage: "not_configured",
                fallbackReason: null,
                message: providerNote,
                loadedTiles: 0,
                tileErrors: 0,
              };
            }
          } catch {
            tilesetStatus = "unavailable (OSM fallback)";
            providerNote = "Cesium ion OSM Buildings failed — using OpenFreeMap fallback.";
            activeProviderStateRef.current = {
              id: "osm_extrusion",
              status: "error",
              coverageStatus: "procedural_buildings",
              photorealisticCoverage: "not_configured",
              fallbackReason: providerNote,
              message: providerNote,
              loadedTiles: 0,
              tileErrors: 1,
            };
          }
        } else if (activeCp.selected === "reearth_buildings") {
          try {
            tilesetStatus = "loading";
            const reearthTileset = await Cesium.Cesium3DTileset.fromUrl(
              REEARTH_BUILDINGS_URL,
            );
            if (!cancelled && !viewer.isDestroyed()) {
              wireTilesetTelemetry(reearthTileset);
              // Opaque neutral architectural tone avoids Cesium's translucent depth-sort overlap.
              reearthTileset.style = new Cesium.Cesium3DTileStyle({
                color: "color('#dfe4ea')",
              });
              viewer.scene.primitives.add(reearthTileset);
              externalTilesetRef.current = reearthTileset;
              activeProviderLabel = "Re:Earth Buildings";
              tilesetStatus = "loaded (3D Tiles 1.1)";
              providerNote = "Free global 3D Tiles 1.1 (OSM + Overture Maps, ODbL — not photogrammetry).";
              activeProviderStateRef.current = {
                id: "reearth_buildings",
                status: "active",
                coverageStatus: "detailed_3d_tiles",
                photorealisticCoverage: "not_configured",
                fallbackReason: null,
                message: providerNote,
                loadedTiles: 0,
                tileErrors: 0,
              };
            }
          } catch {
            tilesetStatus = "unavailable (OpenFreeMap fallback)";
            providerNote = "Re:Earth Buildings unavailable — falling back to OpenFreeMap Global 3D.";
            activeProviderStateRef.current = {
              id: "osm_extrusion",
              status: "error",
              coverageStatus: "procedural_buildings",
              photorealisticCoverage: "not_configured",
              fallbackReason: providerNote,
              message: providerNote,
              loadedTiles: 0,
              tileErrors: 1,
            };
          }
        } else if (
          activeCp.selected === "custom_3d_tiles" &&
          activeCp.customTilesetUrl
        ) {
          try {
            tilesetStatus = "loading";
            const tileset = await Cesium.Cesium3DTileset.fromUrl(
              activeCp.customTilesetUrl,
            );
            if (!cancelled && !viewer.isDestroyed()) {
              wireTilesetTelemetry(tileset);
              viewer.scene.primitives.add(tileset);
              externalTilesetRef.current = tileset;
              activeProviderLabel = "Custom Cesium 3D Tiles";
              tilesetStatus = "loaded";
              providerNote = activeCp.customTilesetUrl;
              activeProviderStateRef.current = {
                id: "custom_3d_tiles",
                status: "active",
                coverageStatus: "detailed_3d_tiles",
                photorealisticCoverage: "available",
                fallbackReason: null,
                message: providerNote,
                loadedTiles: 0,
                tileErrors: 0,
              };
            }
          } catch {
            tilesetStatus = "unavailable (OSM fallback)";
            providerNote = "Custom 3D Tiles failed — using OpenFreeMap fallback.";
            activeProviderStateRef.current = {
              id: "osm_extrusion",
              status: "error",
              coverageStatus: "procedural_buildings",
              photorealisticCoverage: "unavailable",
              fallbackReason: providerNote,
              message: providerNote,
              loadedTiles: 0,
              tileErrors: 1,
            };
          }
        } else if (activeCp.selected === "local_gltf" && activeCp.localGltfUrl && locationRef.current) {
          try {
            const loc0 = locationRef.current;
            const modelMatrix = Cesium.Transforms.eastNorthUpToFixedFrame(
              Cesium.Cartesian3.fromDegrees(loc0.lon, loc0.lat, 0),
            );
            const model = await Cesium.Model.fromGltfAsync({
              url: activeCp.localGltfUrl,
              modelMatrix,
            });
            if (!cancelled && !viewer.isDestroyed()) {
              viewer.scene.primitives.add(model);
              localModelRef.current = model;
              activeProviderLabel = "Local GLB / glTF";
              tilesetStatus = "loaded";
              providerNote = activeCp.localGltfUrl;
              activeProviderStateRef.current = {
                id: "local_gltf",
                status: "active",
                coverageStatus: "detailed_3d_tiles",
                photorealisticCoverage: "not_configured",
                fallbackReason: null,
                message: providerNote,
                loadedTiles: 1,
                tileErrors: 0,
              };
            }
          } catch {
            tilesetStatus = "unavailable (OSM fallback)";
            providerNote = "Local GLB/glTF asset failed to load — using OpenFreeMap fallback.";
            activeProviderStateRef.current = {
              id: "osm_extrusion",
              status: "error",
              coverageStatus: "procedural_buildings",
              photorealisticCoverage: "not_configured",
              fallbackReason: providerNote,
              message: providerNote,
              loadedTiles: 0,
              tileErrors: 1,
            };
          }
        }

        sceneMetaRef.current = {
          activeProviderLabel,
          terrainProviderLabel: terrainLabel,
          imageryProviderLabel: imageryLabel,
          tilesetStatus,
          providerNote,
        };

        const sources = createVectorLayerSources(Cesium);
        for (const ds of Object.values(sources)) {
          await viewer.dataSources.add(ds);
        }

        viewerRef.current = viewer;
        sourcesRef.current = sources;

        // Mount our deterministic custom orbit/tilt/pan/wheel camera controller.
        const controller = new MirrorCameraController(Cesium, viewer, {
          onPickClick: (x, y) => pickAtCanvasXY(x, y, false),
          onDoubleClick: (x, y) => pickAtCanvasXY(x, y, true),
          onInputTelemetry: (tel) => {
            inputTelemetryRef.current = tel;
            if (diagnosticsOpenRef.current) setInputTelemetry(tel);
          },
          onCameraMoved: () => {
            if (viewer.isDestroyed()) return;
            const carto = viewer.camera.positionCartographic;
            const headingDeg =
              ((Cesium.Math.toDegrees(viewer.camera.heading) % 360) + 360) % 360;
            const pitchDeg = Cesium.Math.toDegrees(viewer.camera.pitch);
            setCameraTelemetry({
              altitudeM: carto.height,
              pitchDeg,
              headingDeg,
            });
            setIsTilted3D(pitchDeg > -75);
            onCameraPersistRef.current?.({
              lat: Cesium.Math.toDegrees(carto.latitude),
              lon: Cesium.Math.toDegrees(carto.longitude),
              height_m: carto.height,
              heading_deg: headingDeg,
              pitch_deg: pitchDeg,
              roll_deg: 0,
            });
            refreshLiveTilesetDiagnostics(false);
            // Debounced viewport-grid tile streaming when camera pans/zooms to new tiles anywhere on Earth!
            if (viewportSyncTimerRef.current) {
              window.clearTimeout(viewportSyncTimerRef.current);
            }
            viewportSyncTimerRef.current = window.setTimeout(() => {
              const st = controller.getState();
              const isFar = st.rangeM > 4500;
              const tileKey = latLonToSlippy(st.pivotLat, st.pivotLon).key;
              if (
                tileKey !== lastCenterTileKeyRef.current ||
                isFar !== lastZoomFarRef.current
              ) {
                lastCenterTileKeyRef.current = tileKey;
                lastZoomFarRef.current = isFar;
                void loadGlobalViewportTiles(st.pivotLat, st.pivotLon, st.rangeM);
              }
            }, 450);
          },
        });
        cameraCtrlRef.current = controller;

        setLayers((prev) =>
          prev.map((l) => {
            if (l.id === "imagery") {
              return {
                ...l,
                status: imageryStatus,
                source: imageryLabel,
                note: imageryStatus === "ready" ? null : "Imagery tile source unavailable.",
              };
            }
            if (l.id === "terrain") {
              return {
                ...l,
                status: terrainStatus,
                source: terrainLabel,
                note: terrainNote,
              };
            }
            return l;
          }),
        );

        // Throttled hover telemetry for bottom bar coordinates.
        const moveHandler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
        moveHandler.setInputAction((movement: { endPosition: import("cesium").Cartesian2 }) => {
          const now = performance.now();
          if (now - lastTelemetryMsRef.current < 100) return;
          lastTelemetryMsRef.current = now;

          const cartesian = viewer.camera.pickEllipsoid(
            movement.endPosition,
            viewer.scene.globe.ellipsoid,
          );
          const camCarto = viewer.camera.positionCartographic;
          const hdg = ((Cesium.Math.toDegrees(viewer.camera.heading) % 360) + 360) % 360;
          const pit = Cesium.Math.toDegrees(viewer.camera.pitch);
          if (cartesian) {
            const carto = Cesium.Cartographic.fromCartesian(cartesian);
            onTelemetryChangeRef.current?.({
              lat: Cesium.Math.toDegrees(carto.latitude),
              lon: Cesium.Math.toDegrees(carto.longitude),
              cameraHeightM: camCarto.height,
              headingDeg: hdg,
              pitchDeg: pit,
            });
          }
        }, Cesium.ScreenSpaceEventType.MOUSE_MOVE);
        moveHandlerRef.current = moveHandler;

        setState("ready");
        setViewerReadyTick((t) => t + 1);

        // Read-only diagnostic hook for real browser verification.
        (window as unknown as Record<string, unknown>).__MIRROR_DEBUG__ = {
          getCamera: () => {
            if (viewer.isDestroyed()) return null;
            const c = viewer.camera.positionCartographic;
            return {
              lat: Cesium.Math.toDegrees(c.latitude),
              lon: Cesium.Math.toDegrees(c.longitude),
              heightM: c.height,
              headingDeg: ((Cesium.Math.toDegrees(viewer.camera.heading) % 360) + 360) % 360,
              pitchDeg: Cesium.Math.toDegrees(viewer.camera.pitch),
              pivot: controller.getState(),
            };
          },
          getWheelTelemetry: () => controller.getTelemetry(),
          getRendererInfo: () => rendererStr,
          getProviderState: () => {
            const ts = externalTilesetRef.current;
            const bytes = ts && !ts.isDestroyed() ? ts.totalMemoryUsageInBytes ?? 0 : 0;
            const rb = Cesium.RequestScheduler.requestsByServer;
            return {
              ...activeProviderStateRef.current,
              tilesetMemoryMb: bytes > 0 ? Math.round(bytes / (1024 * 1024)) : null,
              activeProviderLabel: sceneMetaRef.current.activeProviderLabel,
              terrainProviderLabel: sceneMetaRef.current.terrainProviderLabel,
              imageryProviderLabel: sceneMetaRef.current.imageryProviderLabel,
              tilesetStatus: sceneMetaRef.current.tilesetStatus,
              requestLimits: {
                esri: rb["server.arcgisonline.com:443"] ?? null,
                reearth: rb["buildings.reearth.land:443"] ?? null,
                osm: rb["tile.openstreetmap.org:443"] ?? null,
                terrarium: rb["s3.amazonaws.com:443"] ?? null,
              },
            };
          },
          getDiagnosticsText: () =>
            document.querySelector('[aria-label="3D rendering diagnostics"]')?.textContent ?? null,
          getRenderingSettings: () => renderingSettingsRef.current,
          getCanvasInfo: () => {
            const canvas = viewer.scene.canvas;
            const rect = canvas.getBoundingClientRect();
            const cx = rect.left + rect.width / 2;
            const cy = rect.top + rect.height / 2;
            const topEl = document.elementFromPoint(cx, cy);
            return {
              width: rect.width,
              height: rect.height,
              left: rect.left,
              top: rect.top,
              centerElementTag: topEl?.tagName ?? null,
              isCanvasAtCenter: topEl === canvas,
            };
          },
          getPrimitives: () => {
            const solid = buildingPrimitivesRef.current?.solid;
            const roofs = buildingPrimitivesRef.current?.roofs;
            const outline = buildingPrimitivesRef.current?.outline;
            return {
              totalScenePrimitives: viewer.scene.primitives.length,
              buildingSolidReady: Boolean(solid && !solid.isDestroyed() && solid.ready),
              buildingRoofsReady: Boolean(roofs && !roofs.isDestroyed() && roofs.ready),
              buildingOutlineReady: Boolean(outline && !outline.isDestroyed() && outline.ready),
              buildingSolidShow: Boolean(solid && !solid.isDestroyed() && solid.show),
              shadowsEnabled: viewer.shadows,
            };
          },
          getSampleBuildingScreenPos: () => {
            const data = areaDataRef.current;
            if (!data || data.buildings.length === 0 || viewer.isDestroyed()) return null;
            for (const b of data.buildings.slice(0, 80)) {
              const gElev =
                renderingSettingsRef.current.terrainEnabled && terrariumRef.current
                  ? terrariumRef.current.sampleCachedHeight(b.center[1], b.center[0])
                  : 0;
              const pt = Cesium.Cartesian3.fromDegrees(b.center[0], b.center[1], gElev + b.height_m * 0.5);
              const win = Cesium.SceneTransforms.worldToWindowCoordinates(viewer.scene, pt);
              if (
                win &&
                win.x > 100 &&
                win.y > 100 &&
                win.x < viewer.scene.canvas.clientWidth - 100 &&
                win.y < viewer.scene.canvas.clientHeight - 100
              ) {
                const rect = viewer.scene.canvas.getBoundingClientRect();
                return {
                  id: b.id,
                  name: b.name,
                  x: rect.left + win.x,
                  y: rect.top + win.y,
                  heightM: b.height_m,
                };
              }
            }
            return null;
          },
        };
      } catch (err) {
        if (cancelled) return;
        setViewerError(
          err instanceof Error
            ? err.message
            : "Failed to initialize CesiumJS WebGL viewer.",
        );
        setState("error");
      }
    }

    void initViewer();

    return () => {
      cancelled = true;
    };
  }, [hasLocation, geoConfig, cityProviders, pickAtCanvasXY, setState]);

  // Frame active city center with local ENU sunlight & load OSM vector data.
  const activeLocationId = location?.id ?? null;
  useEffect(() => {
    if (!activeLocationId || !viewerRef.current || viewerRef.current.isDestroyed()) {
      return;
    }
    if (lastLoadedLocationIdRef.current === activeLocationId) {
      return;
    }
    const loc = locationRef.current;
    const Cesium = cesiumRef.current;
    const viewer = viewerRef.current;
    if (!loc || !Cesium || !viewer) return;

    lastLoadedLocationIdRef.current = activeLocationId;

    // Local ENU sunlight shining from SE-above -> bright roofs, crisp sunlit vs shaded walls & ground shadows.
    const origin = Cesium.Cartesian3.fromDegrees(loc.lon, loc.lat, 0);
    const enu = Cesium.Transforms.eastNorthUpToFixedFrame(origin);
    const localSunDir = Cesium.Cartesian3.normalize(
      new Cesium.Cartesian3(-0.55, -0.38, -0.74),
      new Cesium.Cartesian3(),
    );
    const worldSunDir = Cesium.Matrix4.multiplyByPointAsVector(
      enu,
      localSunDir,
      new Cesium.Cartesian3(),
    );
    Cesium.Cartesian3.normalize(worldSunDir, worldSunDir);
    viewer.scene.light = new Cesium.DirectionalLight({
      direction: worldSunDir,
      color: Cesium.Color.WHITE,
      intensity: 1.9,
    });

    const preset = CAMERA_PRESETS.find((p) => p.id === DEFAULT_CAMERA_PRESET) ?? CAMERA_PRESETS[1];
    lastCenterTileKeyRef.current = latLonToSlippy(loc.lat, loc.lon).key;
    lastZoomFarRef.current = false;

    const initialElev =
      renderingSettingsRef.current.terrainEnabled && terrariumRef.current
        ? terrariumRef.current.sampleCachedHeight(loc.lat, loc.lon)
        : 0;
    cameraCtrlRef.current?.setTargetInstant(
      loc.lat,
      loc.lon,
      preset.headingDeg,
      preset.pitchDeg,
      preset.rangeM,
      initialElev + 8,
    );
    setActivePreset(preset.id);
    setIsTilted3D(true);

    // Fetch DEM elevation first, elevate camera pivot right onto terrain, then stream viewport 3D tiles.
    void (async () => {
      if (renderingSettingsRef.current.terrainEnabled && terrariumRef.current) {
        try {
          const elev = await terrariumRef.current.sampleHeightAsync(loc.lat, loc.lon);
          if (lastLoadedLocationIdRef.current === activeLocationId && elev > 1) {
            cameraCtrlRef.current?.setTargetInstant(
              loc.lat,
              loc.lon,
              preset.headingDeg,
              preset.pitchDeg,
              preset.rangeM,
              elev + 8,
            );
          }
        } catch {
          // Ellipsoid fallback
        }
      }
      await loadGlobalViewportTiles(loc.lat, loc.lon, preset.rangeM);
    })();
  }, [activeLocationId, viewerReadyTick, loadGlobalViewportTiles]);

  // Push live telemetry snapshot up to SettingsView cleanly.
  useEffect(() => {
    const perfMem = (
      performance as unknown as {
        memory?: { usedJSHeapSize: number; jsHeapSizeLimit: number };
      }
    ).memory;
    const ap = activeProviderStateRef.current;
    const isExtActive =
      ap.id === "google_3d_tiles" ||
      ap.id === "cesium_osm_buildings" ||
      ap.id === "reearth_buildings" ||
      ap.id === "custom_3d_tiles";
    const countAvailable = diagnostics?.renderedCountAvailable ?? !isExtActive;
    onLiveTelemetryRef.current?.({
      activeProviderId: ap.id,
      activeProviderLabel: sceneMetaRef.current.activeProviderLabel,
      providerStatus: ap.status,
      coverageStatus: ap.coverageStatus,
      photorealisticCoverage: ap.photorealisticCoverage,
      fallbackReason: ap.fallbackReason,
      providerMessage: ap.message,
      imageryProvider: sceneMetaRef.current.imageryProviderLabel,
      terrainProvider: sceneMetaRef.current.terrainProviderLabel,
      tilesetStatus: sceneMetaRef.current.tilesetStatus,
      loadedTiles: ap.loadedTiles,
      tileErrors: ap.tileErrors,
      buildingCount: countAvailable ? (diagnostics?.addedToScene ?? 0) : null,
      realHeightCount: countAvailable ? (diagnostics?.realHeight ?? 0) : null,
      estimatedHeightCount: countAvailable ? (diagnostics?.estimatedHeight ?? 0) : null,
      renderedCountAvailable: countAvailable,
      metadataBuildingCount: diagnostics?.metadataBuildings ?? 0,
      proceduralSuppressed: diagnostics?.proceduralSuppressed ?? isExtActive,
      estimatedVramMb: diagnostics?.estimatedVramMb ?? null,
      qualityMode: qualityModeRef.current,
      gpuRenderer: webglRenderer,
      jsHeapUsedMb: perfMem ? Math.round(perfMem.usedJSHeapSize / (1024 * 1024)) : null,
      jsHeapLimitMb: perfMem ? Math.round(perfMem.jsHeapSizeLimit / (1024 * 1024)) : null,
      renderError: viewerError,
    });
  }, [diagnostics, webglRenderer, viewerError, renderingSettings, activeLocationId]);

  // Final cleanup on unmount.
  useEffect(() => {
    return () => {
      if (viewportSyncTimerRef.current) {
        window.clearTimeout(viewportSyncTimerRef.current);
      }
      streamerRef.current.cancelAll();
      areaAbortRef.current?.abort();
      cameraCtrlRef.current?.dispose();
      cameraCtrlRef.current = null;
      moveHandlerRef.current?.destroy();
      moveHandlerRef.current = null;
      disposeBuildingPrimitives(viewerRef.current, buildingPrimitivesRef.current);
      buildingPrimitivesRef.current = null;
      if (viewerRef.current && !viewerRef.current.isDestroyed()) {
        if (externalTilesetRef.current) {
          viewerRef.current.scene.primitives.remove(externalTilesetRef.current);
          externalTilesetRef.current = null;
        }
        if (localModelRef.current) {
          viewerRef.current.scene.primitives.remove(localModelRef.current);
          localModelRef.current = null;
        }
        viewerRef.current.destroy();
      }
      viewerRef.current = null;
      sourcesRef.current = null;
      cesiumRef.current = null;
      lastLoadedLocationIdRef.current = null;
    };
  }, []);

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onFsChange);
    return () => document.removeEventListener("fullscreenchange", onFsChange);
  }, []);

  const handleToggleLayer = useCallback(
    (id: LayerId) => {
      setVisibility((prev) => {
        const nextVal = !prev[id];
        const next = { ...prev, [id]: nextVal };

        if (id === "imagery" && imageryLayerRef.current) {
          imageryLayerRef.current.show = nextVal;
        } else if (id === "terrain" && viewerRef.current && cesiumRef.current) {
          const viewer = viewerRef.current;
          const Cesium = cesiumRef.current;
          if (!nextVal) {
            viewer.terrainProvider = new Cesium.EllipsoidTerrainProvider();
          } else if (geoConfig.terrainUrl) {
            void Cesium.CesiumTerrainProvider.fromUrl(geoConfig.terrainUrl).then((t) => {
              if (!viewer.isDestroyed()) viewer.terrainProvider = t;
            });
          } else if (terrariumRef.current) {
            viewer.terrainProvider = terrariumRef.current.provider;
          }
        } else if (id === "buildings") {
          const group = buildingPrimitivesRef.current;
          if (group?.solid && !group.solid.isDestroyed()) group.solid.show = nextVal;
          if (group?.roofs && !group.roofs.isDestroyed()) group.roofs.show = nextVal;
          if (group?.outline && !group.outline.isDestroyed()) group.outline.show = nextVal;
          if (externalTilesetRef.current && !externalTilesetRef.current.isDestroyed()) {
            externalTilesetRef.current.show = nextVal;
          }
          setDiagnostics((d) => {
            if (!d) return d;
            if (d.externalTilesetActive) return d;
            return { ...d, visible: nextVal ? d.addedToScene : 0 };
          });
        } else if (id === "roads") {
          const group = buildingPrimitivesRef.current;
          if (group?.sidewalks && !group.sidewalks.isDestroyed()) group.sidewalks.show = nextVal;
          if (group?.asphalt && !group.asphalt.isDestroyed()) group.asphalt.show = nextVal;
          if (group?.markings && !group.markings.isDestroyed()) {
            group.markings.show = nextVal && (renderingSettingsRef.current.roadMarkingsEnabled ?? true);
          }
          if (sourcesRef.current?.roads) sourcesRef.current.roads.show = nextVal;
        } else if (id === "bridges") {
          const group = buildingPrimitivesRef.current;
          if (group?.bridgeDecks && !group.bridgeDecks.isDestroyed()) group.bridgeDecks.show = nextVal;
          if (group?.bridgeParapets && !group.bridgeParapets.isDestroyed()) group.bridgeParapets.show = nextVal;
          if (sourcesRef.current?.bridges) sourcesRef.current.bridges.show = nextVal;
        } else if (id === "railways") {
          const group = buildingPrimitivesRef.current;
          if (group?.railBallast && !group.railBallast.isDestroyed()) group.railBallast.show = nextVal;
          if (sourcesRef.current?.railways) sourcesRef.current.railways.show = nextVal;
        } else if (id === "water") {
          const group = buildingPrimitivesRef.current;
          if (group?.waterSurface && !group.waterSurface.isDestroyed()) group.waterSurface.show = nextVal;
          if (sourcesRef.current?.water) sourcesRef.current.water.show = nextVal;
        } else if (sourcesRef.current && id in sourcesRef.current) {
          sourcesRef.current[id as keyof VectorLayerSources].show = nextVal;
        }

        return next;
      });
      setLayers((prev) =>
        prev.map((l) => (l.id === id ? { ...l, visible: !l.visible } : l)),
      );
    },
    [geoConfig.terrainUrl],
  );

  const handleToggleBuildingCategory = useCallback((category: string) => {
    setFilters((prev) => {
      const exists = prev.buildingCategories.includes(category);
      return {
        ...prev,
        buildingCategories: exists
          ? prev.buildingCategories.filter((c) => c !== category)
          : [...prev.buildingCategories, category],
      };
    });
  }, []);

  const handleToggleInfraCategory = useCallback((category: string) => {
    setFilters((prev) => {
      const exists = prev.infraCategories.includes(category);
      return {
        ...prev,
        infraCategories: exists
          ? prev.infraCategories.filter((c) => c !== category)
          : [...prev.infraCategories, category],
      };
    });
  }, []);

  const handleClearFilters = useCallback(() => {
    setFilters({ buildingCategories: [], infraCategories: [] });
  }, []);

  const handleZoomIn = () => cameraCtrlRef.current?.zoomByFactor(0.68, "button_zoom_in");
  const handleZoomOut = () => cameraCtrlRef.current?.zoomByFactor(1.45, "button_zoom_out");

  const handleSelectPreset = (presetId: CameraPresetId) => {
    const loc = locationRef.current;
    if (!loc || !cameraCtrlRef.current) return;
    const preset = CAMERA_PRESETS.find((p) => p.id === presetId) ?? CAMERA_PRESETS[1];
    const elev =
      renderingSettingsRef.current.terrainEnabled && terrariumRef.current
        ? terrariumRef.current.sampleCachedHeight(loc.lat, loc.lon)
        : 0;
    cameraCtrlRef.current.flyToTarget(
      loc.lat,
      loc.lon,
      preset.headingDeg,
      preset.pitchDeg,
      preset.rangeM,
      elev + 8,
      0.85,
    );
    setActivePreset(presetId);
    setIsTilted3D(preset.pitchDeg > -75);
  };

  const handleResetCamera = () => handleSelectPreset(DEFAULT_CAMERA_PRESET);
  const handleResetNorth = () => cameraCtrlRef.current?.resetNorth();
  const handleToggleTilt = () => handleSelectPreset(isTilted3D ? "top_down" : "neighbourhood");

  const handleToggleFullscreen = () => {
    const el = shellRef.current;
    if (!el) return;
    if (!document.fullscreenElement) {
      void el.requestFullscreen?.();
    } else {
      void document.exitFullscreen?.();
    }
  };

  const handleSelectSearchResult = useCallback(
    (result: BuildingSearchResult) => {
      const [lon, lat] = result.coordinates;
      const elev =
        renderingSettingsRef.current.terrainEnabled && terrariumRef.current
          ? terrariumRef.current.sampleCachedHeight(lat, lon)
          : 0;
      const cur = cameraCtrlRef.current?.getState();
      const targetRange = Math.max(150, Math.min(420, (result.height_m ?? 10) * 2.4));
      cameraCtrlRef.current?.flyToTarget(
        lat,
        lon,
        cur?.headingDeg ?? 22,
        -32,
        targetRange,
        elev + Math.max(6, (result.height_m ?? 8) * 0.45),
        0.85,
      );
      setActivePreset("street_level");

      const apId: string = activeProviderStateRef.current.id;
      const isExt =
        apId === "google_3d_tiles" ||
        apId === "cesium_osm_buildings" ||
        apId === "reearth_buildings" ||
        apId === "custom_3d_tiles";
      if (isExt) {
        // Keep Re:Earth / external 3D Tiles strictly separated from OpenFreeMap building metadata.
        return;
      }

      const Cesium = cesiumRef.current;
      const record = metadataRef.current.get(result.raw_id);
      const srcBldg = areaDataRef.current?.buildings.find((b) => b.id === result.raw_id);
      if (!record || !srcBldg || !Cesium) return;

      clearSelection();
      const solid = buildingPrimitivesRef.current?.solid;
      if (solid && !solid.isDestroyed()) {
        try {
          const attrs = solid.getGeometryInstanceAttributes(result.raw_id);
          if (attrs) {
            attrs.color = Cesium.ColorGeometryInstanceAttribute.toValue(
              Cesium.Color.fromCssColorString("#2563eb").withAlpha(1.0),
            );
          }
        } catch {
          // Ignore if primitive attributes aren't ready yet.
        }
      }
      selectedRef.current = { id: result.raw_id, isBuilding: true };
      const intel = buildBuildingIntelligence({
        provider: srcBldg.source ?? sceneMetaRef.current.activeProviderLabel,
        attribution: srcBldg.attribution ?? record.info.attribution,
        buildingId: result.raw_id,
        osmId: srcBldg.osm_id,
        name: srcBldg.name,
        coordinates: srcBldg.center,
        polygon: srcBldg.polygon,
        heightM: srcBldg.height_m,
        heightSource: srcBldg.height_source,
        levels: srcBldg.levels,
        levelsQuality: srcBldg.levels_quality,
        address: srcBldg.address,
        buildingType: srcBldg.building_type,
        roofInfo: srcBldg.roof_info,
        rawTags: srcBldg.tags ?? {},
        areaData: areaDataRef.current,
      });
      setSelectedFeature({ ...record.info, intelligence: intel });
      void inspectBuildingApi({
        provider: intel.provider,
        attribution: intel.source_attribution,
        building_id: intel.building_id,
        osm_id: srcBldg.osm_id,
        name: intel.name,
        coordinates: intel.coordinates,
        polygon: srcBldg.polygon,
        height_m: intel.height_m,
        height_source: srcBldg.height_source,
        height_quality: srcBldg.height_quality,
        levels: srcBldg.levels,
        levels_quality: srcBldg.levels_quality,
        address: srcBldg.address,
        building_type: srcBldg.building_type,
        roof_info: srcBldg.roof_info,
        raw_tags: intel.raw_tags,
      }).catch(() => {
        // Local-first: silently ignore if backend is offline.
      });
    },
    [clearSelection],
  );

  const handleLoadCurrentView = () => {
    const ctrl = cameraCtrlRef.current;
    if (ctrl) {
      const st = ctrl.getState();
      void loadGlobalViewportTiles(st.pivotLat, st.pivotLon, st.rangeM, { forceRefresh: true });
    } else if (locationRef.current) {
      void loadGlobalViewportTiles(locationRef.current.lat, locationRef.current.lon, 380, {
        forceRefresh: true,
      });
    }
  };

  // Mount and dispose TrafficLayerController cleanly alongside viewer lifecycle.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium || viewerReadyTick === 0) return;
    const ctrl = new TrafficLayerController(
      Cesium,
      viewer,
      (la, lo) =>
        renderingSettingsRef.current.terrainEnabled && terrariumRef.current
          ? terrariumRef.current.sampleCachedHeight(la, lo) ?? 0
          : 0,
    );
    trafficLayerRef.current = ctrl;
    return () => {
      ctrl.dispose();
      if (trafficLayerRef.current === ctrl) {
        trafficLayerRef.current = null;
      }
    };
  }, [viewerReadyTick]);

  // Sync simulated vehicles, congestion overlay, and intersection signals into 3D scene.
  useEffect(() => {
    const ctrl = trafficLayerRef.current;
    if (!ctrl || !traffic) return;
    ctrl.setOptions({
      visible: traffic.trafficVisible,
      showCongestion: traffic.congestionVisible,
      showSignals: traffic.signalsVisible,
      selectedVehicleId: traffic.selectedVehicleId,
    });
    ctrl.update(traffic.simState);
  }, [
    viewerReadyTick,
    traffic?.simState,
    traffic?.trafficVisible,
    traffic?.congestionVisible,
    traffic?.signalsVisible,
    traffic?.selectedVehicleId,
  ]);

  const handleFocusTrafficCoords = useCallback((lat: number, lon: number) => {
    if (!cameraCtrlRef.current) return;
    const cur = cameraCtrlRef.current.getState();
    cameraCtrlRef.current.flyToTarget(lat, lon, cur.headingDeg, Math.max(cur.pitchDeg, -36), 240, 6, 0.75);
  }, []);

  // Mount and dispose EnvironmentLayerController cleanly alongside viewer lifecycle.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium || viewerReadyTick === 0) return;
    const ctrl = new EnvironmentLayerController(
      Cesium,
      viewer,
      (la, lo) =>
        renderingSettingsRef.current.terrainEnabled && terrariumRef.current
          ? terrariumRef.current.sampleCachedHeight(la, lo) ?? 0
          : 0,
    );
    envLayerRef.current = ctrl;
    return () => {
      ctrl.dispose();
      if (envLayerRef.current === ctrl) {
        envLayerRef.current = null;
      }
    };
  }, [viewerReadyTick]);

  // Sync environmental stations, 3x3 heat grid, wind vectors, and rainfall markers.
  useEffect(() => {
    const ctrl = envLayerRef.current;
    if (!ctrl || !environment) return;
    ctrl.update(
      environment.analytics,
      environment.layerToggles,
      environment.selectedStationId,
    );
  }, [
    viewerReadyTick,
    environment?.analytics,
    environment?.layerToggles,
    environment?.selectedStationId,
  ]);

  // Evacuation overlays belong to one city; drop them when the city changes.
  useEffect(() => () => publishEvacuationMap(null), [location?.name]);

  // Mount and dispose DisasterLayerController cleanly alongside viewer lifecycle.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium || viewerReadyTick === 0) return;
    const ctrl = new DisasterLayerController(Cesium, viewer);
    disasterLayerRef.current = ctrl;
    return () => {
      ctrl.dispose();
      if (disasterLayerRef.current === ctrl) {
        disasterLayerRef.current = null;
      }
    };
  }, [viewerReadyTick]);

  // Render ONLY scenario bounding box and center marker (no fabricated hazard effects in Step 6.1).
  useEffect(() => {
    const ctrl = disasterLayerRef.current;
    if (!ctrl || !disaster) return;
    ctrl.update(disaster.activeScenario, disaster.boundaryVisible);
  }, [viewerReadyTick, disaster?.activeScenario, disaster?.boundaryVisible]);

  // Mount and dispose FloodLayerController inside DisasterLayerController's 'flood' slot.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium || viewerReadyTick === 0) return;
    const ctrl = new FloodLayerController(
      Cesium,
      viewer,
      (la, lo) =>
        renderingSettingsRef.current.terrainEnabled && terrariumRef.current
          ? terrariumRef.current.sampleCachedHeight(la, lo) ?? 0
          : 0,
    );
    floodLayerRef.current = ctrl;
    disasterLayerRef.current?.registerSlot("flood", () => ctrl.dispose());
    return () => {
      ctrl.dispose();
      if (floodLayerRef.current === ctrl) {
        floodLayerRef.current = null;
      }
    };
  }, [viewerReadyTick]);

  // Sync flood extent, depth categories, D8 flow vectors, and building/road exposure markers.
  useEffect(() => {
    const ctrl = floodLayerRef.current;
    if (!ctrl || !flood) return;
    const bCoords = new Map<string, { lat: number; lon: number }>();
    const rCoords = new Map<string, { lat: number; lon: number }>();
    const area = areaDataRef.current;
    if (area) {
      for (const b of area.buildings) {
        bCoords.set(b.id, { lat: b.center[1], lon: b.center[0] });
      }
      for (const rd of area.roads) {
        if (rd.coordinates.length > 0) {
          const mid = rd.coordinates[Math.floor(rd.coordinates.length / 2)];
          rCoords.set(rd.id, { lat: mid[1], lon: mid[0] });
        }
      }
    }
    ctrl.update({
      extent: flood.extent,
      onStatus: flood.setRenderStatus,
      flow: flood.flow,
      exposure: flood.exposure,
      toggles: flood.toggles,
      buildingCoords: bCoords,
      roadCoords: rCoords,
    });
  }, [
    viewerReadyTick,
    flood?.extent,
    flood?.flow,
    flood?.exposure,
    flood?.toggles,
  ]);

  const handleComputeFloodExposure = useCallback(() => {
    if (!flood || !areaDataRef.current) return;
    const bPayload = areaDataRef.current.buildings.slice(0, 2000).map((b) => ({
      id: b.id,
      name: b.name,
      category: b.category,
      center_lat: b.center[1],
      center_lon: b.center[0],
    }));
    const rPayload = areaDataRef.current.roads
      .filter((r) => r.coordinates.length > 0)
      .slice(0, 1500)
      .map((r) => {
        const mid = r.coordinates[Math.floor(r.coordinates.length / 2)];
        return {
          id: r.id,
          name: r.name,
          category: r.category,
          center_lat: mid[1],
          center_lon: mid[0],
        };
      });
    void flood.computeExposure(bPayload, rPayload);
  }, [flood]);

  const handleSelectFloodBuildingId = useCallback(
    (buildingId: string) => {
      const b = areaDataRef.current?.buildings.find((x) => x.id === buildingId);
      if (!b) return;
      handleSelectSearchResult({
        building_id: b.id,
        raw_id: b.id,
        id_is_stable: true,
        id_scheme: "openfreemap_tile",
        name: b.name,
        classification: "unknown",
        height_m: b.height_m,
        height_status: b.height_quality === "real" ? "VERIFIED" : "ESTIMATED",
        match_reason: "flood_exposure",
        coordinates: b.center,
        provider: b.source,
      });
    },
    [handleSelectSearchResult],
  );

  // Mount and dispose FireLayerController inside DisasterLayerController's 'fire' slot.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium || viewerReadyTick === 0) return;
    const ctrl = new FireLayerController(
      Cesium,
      viewer,
      (la, lo) =>
        renderingSettingsRef.current.terrainEnabled && terrariumRef.current
          ? terrariumRef.current.sampleCachedHeight(la, lo) ?? 0
          : 0,
    );
    fireLayerRef.current = ctrl;
    disasterLayerRef.current?.registerSlot("fire", () => ctrl.dispose());
    return () => {
      ctrl.dispose();
      if (fireLayerRef.current === ctrl) {
        fireLayerRef.current = null;
      }
    };
  }, [viewerReadyTick]);

  // Sync active fire, burned area, barriers, fire front, heat overlay, wind vector & exposure markers.
  useEffect(() => {
    const ctrl = fireLayerRef.current;
    if (!ctrl || !fire) return;
    const bCoords = new Map<string, { lat: number; lon: number }>();
    const rCoords = new Map<string, { lat: number; lon: number }>();
    const area = areaDataRef.current;
    if (area) {
      for (const b of area.buildings) {
        bCoords.set(b.id, { lat: b.center[1], lon: b.center[0] });
      }
      for (const rd of area.roads) {
        if (rd.coordinates.length > 0) {
          const mid = rd.coordinates[Math.floor(rd.coordinates.length / 2)];
          rCoords.set(rd.id, { lat: mid[1], lon: mid[0] });
        }
      }
    }
    ctrl.update({
      spread: fire.spread,
      heat: fire.heat,
      exposure: fire.exposure,
      ignitions: fire.state?.ignition_points ?? [],
      toggles: fire.toggles,
      buildingCoords: bCoords,
      roadCoords: rCoords,
    });
  }, [
    viewerReadyTick,
    fire?.spread,
    fire?.heat,
    fire?.exposure,
    fire?.state?.ignition_points,
    fire?.toggles,
  ]);

  // Frame the active fire scenario ONCE when its grid is prepared so ignition and perimeter
  // sit cleanly in the unobstructed map viewport between left/right panels.
  // Never re-runs on simulation steps so manual camera controls stay fully intact.
  useEffect(() => {
    const sc = disaster?.activeScenario;
    if (!sc || sc.scenario_type !== "FIRE") {
      lastFramedFireKeyRef.current = null;
      return;
    }
    const grid = fire?.diagnostics?.grid;
    const ctrl = cameraCtrlRef.current;
    if (!grid || !ctrl) return;
    const ign = fire?.state?.ignition_points?.[0];
    const frameKey = `${sc.scenario_id}:${grid.rows}x${grid.cols}:${ign ? `${ign.lat.toFixed(4)},${ign.lon.toFixed(4)}` : "center"}`;
    if (lastFramedFireKeyRef.current === frameKey) return;
    lastFramedFireKeyRef.current = frameKey;

    const spanLatM = Math.abs(sc.bbox.north - sc.bbox.south) * 111320;
    const cosLat = Math.max(0.05, Math.cos((sc.center_lat * Math.PI) / 180));
    const spanLonM = Math.abs(sc.bbox.east - sc.bbox.west) * 111320 * cosLat;
    const targetRangeM = Math.max(2200, Math.min(6200, Math.max(spanLatM, spanLonM) * 1.15));

    // Compensate horizontally for the right-side DisasterPanel + MapControls (~358 px)
    // vs left-side LayerManager (~238 px when open) so the fire perimeter centers in usable space.
    const shellW = shellRef.current?.clientWidth ?? window.innerWidth;
    const leftBlockedPx = layerPanelOpen ? 238 : 10;
    const rightBlockedPx = disasterPanelOpen ? 358 : 54;
    const pxShift = (rightBlockedPx - leftBlockedPx) * 0.5;
    const fovScaleMPerPx = (targetRangeM * 1.15) / Math.max(400, shellW);
    const eastOffsetM = pxShift * fovScaleMPerPx;
    const dLonOffset = eastOffsetM / (111320 * cosLat);

    const baseLat = ign ? (ign.lat * 0.6 + sc.center_lat * 0.4) : sc.center_lat;
    const baseLon = ign ? (ign.lon * 0.6 + sc.center_lon * 0.4) : sc.center_lon;
    ctrl.flyToTarget(baseLat, baseLon + dLonOffset, 0, -58, targetRangeM, 0, 0.9);
  }, [
    viewerReadyTick,
    disaster?.activeScenario?.scenario_id,
    disaster?.activeScenario?.scenario_type,
    fire?.diagnostics?.grid,
    fire?.state?.ignition_points,
    layerPanelOpen,
    disasterPanelOpen,
  ]);

  const handlePrepareFireGrid = useCallback(
    (fetchDem: boolean) => {
      if (!fire) return;
      const area = areaDataRef.current;
      const buildings = (area?.buildings ?? []).slice(0, 2000).map((b) => ({
        id: b.id,
        name: b.name,
        category: b.category,
        center_lat: b.center[1],
        center_lon: b.center[0],
        tags: b.tags,
      }));
      const roads = (area?.roads ?? [])
        .filter((r) => r.coordinates.length >= 2)
        .slice(0, 1000)
        .map((r) => ({
          id: r.id,
          name: r.name,
          category: r.category,
          coordinates: r.coordinates.slice(0, 80),
        }));
      const vegetation_polygons = (area?.parks ?? [])
        .filter((p) => p.geometry_type === "Polygon" && p.coordinates.length >= 3)
        .slice(0, 400)
        .map((p) => ({
          id: p.id,
          name: p.name,
          category: p.category,
          tags: p.tags,
          coordinates: p.coordinates.slice(0, 120),
        }));
      const water_polygons = (area?.water ?? [])
        .filter((w) => w.geometry_type === "Polygon" && w.coordinates.length >= 3)
        .slice(0, 300)
        .map((w) => ({
          id: w.id,
          name: w.name,
          category: w.category,
          tags: w.tags,
          coordinates: w.coordinates.slice(0, 120),
        }));
      void fire.prepare({ buildings, roads, vegetation_polygons, water_polygons, fetch_dem: fetchDem });
    },
    [fire],
  );

  const handleComputeFireExposure = useCallback(() => {
    if (!fire || !areaDataRef.current) return;
    const bPayload = areaDataRef.current.buildings.slice(0, 2000).map((b) => ({
      id: b.id,
      name: b.name,
      category: b.category,
      center_lat: b.center[1],
      center_lon: b.center[0],
    }));
    const rPayload = areaDataRef.current.roads
      .filter((r) => r.coordinates.length > 0)
      .slice(0, 1500)
      .map((r) => {
        const mid = r.coordinates[Math.floor(r.coordinates.length / 2)];
        return {
          id: r.id,
          name: r.name,
          category: r.category,
          center_lat: mid[1],
          center_lon: mid[0],
        };
      });
    void fire.computeExposure(bPayload, rPayload);
  }, [fire]);

  // Mount and dispose EarthquakeLayerController inside DisasterLayerController's 'earthquake' slot.
  useEffect(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium || viewerReadyTick === 0) return;
    const ctrl = new EarthquakeLayerController(
      Cesium,
      viewer,
      (la, lo) =>
        renderingSettingsRef.current.terrainEnabled && terrariumRef.current
          ? terrariumRef.current.sampleCachedHeight(la, lo) ?? 0
          : 0,
    );
    earthquakeLayerRef.current = ctrl;
    disasterLayerRef.current?.registerSlot("earthquake", () => ctrl.dispose());
    return () => {
      ctrl.dispose();
      if (earthquakeLayerRef.current === ctrl) {
        earthquakeLayerRef.current = null;
      }
    };
  }, [viewerReadyTick]);

  // Sync earthquake shaking heatmap, rings, epicentre, sweep ring, and exposure markers.
  useEffect(() => {
    const ctrl = earthquakeLayerRef.current;
    if (!ctrl || !earthquake) return;
    const bCoords = new Map<string, { lat: number; lon: number }>();
    const iCoords = new Map<string, { lat: number; lon: number }>();
    const area = areaDataRef.current;
    if (area) {
      for (const b of area.buildings) {
        bCoords.set(b.id, { lat: b.center[1], lon: b.center[0] });
      }
      for (const rd of area.roads) {
        if (rd.coordinates.length > 0) {
          const mid = rd.coordinates[Math.floor(rd.coordinates.length / 2)];
          iCoords.set(rd.id, { lat: mid[1], lon: mid[0] });
        }
      }
      for (const br of area.bridges) {
        if (br.coordinates.length > 0) {
          const mid = br.coordinates[Math.floor(br.coordinates.length / 2)];
          iCoords.set(br.id, { lat: mid[1], lon: mid[0] });
        }
      }
      for (const rl of area.railways) {
        if (rl.coordinates.length > 0) {
          const mid = rl.coordinates[Math.floor(rl.coordinates.length / 2)];
          iCoords.set(rl.id, { lat: mid[1], lon: mid[0] });
        }
      }
      for (const fc of area.facilities) {
        if (fc.coordinates.length > 0) {
          const mid = fc.coordinates[Math.floor(fc.coordinates.length / 2)];
          iCoords.set(fc.id, { lat: mid[1], lon: mid[0] });
        }
      }
    }
    ctrl.update({
      shaking: earthquake.shaking,
      buildings: earthquake.buildings,
      infrastructure: earthquake.infrastructure,
      toggles: earthquake.toggles,
      buildingCoords: bCoords,
      infraCoords: iCoords,
    });
  }, [
    viewerReadyTick,
    earthquake?.shaking,
    earthquake?.buildings,
    earthquake?.infrastructure,
    earthquake?.toggles,
  ]);

  // One-shot camera framing when an earthquake grid is prepared.
  useEffect(() => {
    const sc = disaster?.activeScenario;
    if (!sc || sc.scenario_type !== "EARTHQUAKE") {
      lastFramedEqKeyRef.current = null;
      return;
    }
    const grid = earthquake?.diagnostics?.grid;
    const ctrl = cameraCtrlRef.current;
    if (!grid || !ctrl || !earthquake?.state) return;
    const key = `${sc.scenario_id}:${grid.rows}x${grid.cols}:${earthquake.state.epicentre_lat.toFixed(4)},${earthquake.state.epicentre_lon.toFixed(4)}`;
    if (lastFramedEqKeyRef.current === key) return;
    lastFramedEqKeyRef.current = key;
    const rangeM = Math.max(4000, Math.min(22000, earthquake.state.analysis_radius_km * 2400));
    ctrl.flyToTarget(earthquake.state.epicentre_lat, earthquake.state.epicentre_lon, 0, -64, rangeM, 0, 0.9);
  }, [
    viewerReadyTick,
    disaster?.activeScenario?.scenario_id,
    disaster?.activeScenario?.scenario_type,
    earthquake?.diagnostics?.grid,
    earthquake?.state?.epicentre_lat,
    earthquake?.state?.epicentre_lon,
    earthquake?.state?.analysis_radius_km,
  ]);

  const handlePrepareEarthquakeGrid = useCallback(() => {
    if (!earthquake) return;
    const area = areaDataRef.current;
    const epiLat =
      earthquake.state?.epicentre_lat ??
      disaster?.activeScenario?.center_lat ??
      location?.lat ??
      0;
    const epiLon =
      earthquake.state?.epicentre_lon ??
      disaster?.activeScenario?.center_lon ??
      location?.lon ??
      0;
    const radiusKm = earthquake.state?.analysis_radius_km ?? 5.0;

    // Deterministic dedup + epicentre-priority + fair radial×azimuth stratified spatial selection
    const bSample = selectSpatiallyRepresentative(area?.buildings ?? [], {
      getId: (b) => b.id,
      getCoords: (b) => (b.center?.length >= 2 ? { lat: b.center[1], lon: b.center[0] } : null),
      getFingerprint: (b) =>
        `${b.name ?? ""}|${b.category ?? ""}|${b.building_type ?? ""}|${b.height_m ?? ""}|${b.levels ?? ""}`,
      epicentreLat: epiLat,
      epicentreLon: epiLon,
      analysisRadiusKm: radiusKm,
      maxItems: 2000,
    });
    const buildings = bSample.selected.map((b) => ({
      id: b.id,
      name: b.name,
      category: b.category,
      building_type: b.building_type,
      center_lat: b.center[1],
      center_lon: b.center[0],
      height_m: b.height_m,
      height_source: b.height_source,
      levels: b.levels,
      tags: b.tags,
    }));

    const infra: {
      id: string;
      name: string | null;
      layer: "roads" | "bridges" | "railways" | "facilities" | "other";
      category: string | null;
      center_lat: number;
      center_lon: number;
    }[] = [];
    const infraCoverage: Record<string, import("@/types/earthquake").EarthquakeLayerCoverage> = {};

    const sampleLayer = (
      items: { id: string; name: string | null; category: string | null; coordinates: [number, number][] }[],
      layer: "roads" | "bridges" | "railways" | "facilities",
      limit: number,
    ) => {
      const res = selectSpatiallyRepresentative(items, {
        getId: (it) => it.id,
        getCoords: (it) => {
          if (!it.coordinates || it.coordinates.length === 0) return null;
          const mid = it.coordinates[Math.floor(it.coordinates.length / 2)];
          return { lat: mid[1], lon: mid[0] };
        },
        getFingerprint: (it) => `${layer}|${it.name ?? ""}|${it.category ?? ""}|${it.coordinates?.length ?? 0}`,
        epicentreLat: epiLat,
        epicentreLon: epiLon,
        analysisRadiusKm: radiusKm,
        maxItems: limit,
      });
      infraCoverage[layer] = res.coverage;
      for (const it of res.selected) {
        const mid = it.coordinates[Math.floor(it.coordinates.length / 2)];
        infra.push({
          id: it.id,
          name: it.name,
          layer,
          category: it.category,
          center_lat: mid[1],
          center_lon: mid[0],
        });
      }
    };

    sampleLayer(area?.roads ?? [], "roads", 1000);
    sampleLayer(area?.bridges ?? [], "bridges", 400);
    sampleLayer(area?.railways ?? [], "railways", 300);
    sampleLayer(area?.facilities ?? [], "facilities", 300);

    void earthquake.prepare({
      buildings,
      infrastructure: infra,
      building_coverage: bSample.coverage,
      infrastructure_coverage: infraCoverage,
    });
  }, [earthquake, disaster?.activeScenario?.center_lat, disaster?.activeScenario?.center_lon, location?.lat, location?.lon]);

  useEffect(() => onMapState?.({ layers, selected: selectedFeature }), [layers, selectedFeature, onMapState]);
  useEffect(() => {
    if (command?.type === "set_layer") {
      const layer = layers.find((l) => l.id === command.layer);
      if (layer && layer.visible !== command.enabled) handleToggleLayer(layer.id);
    } else if (command?.type === "fly_to") {
      cameraCtrlRef.current?.flyToTarget(command.lat, command.lon, 0, -45, 1200);
    }
  }, [command?.nonce]);
  useEffect(() => registerViewport?.(() => {
    const viewer = viewerRef.current;
    const Cesium = cesiumRef.current;
    if (!viewer || viewer.isDestroyed() || !Cesium) return null;
    const rect = viewer.camera.computeViewRectangle();
    const deg = Cesium.Math.toDegrees;
    return rect ? { south: deg(rect.south), west: deg(rect.west), north: deg(rect.north), east: deg(rect.east) } : null;
  }), [registerViewport]);

  return (
    <div ref={shellRef} className="viewer-shell" data-testid="cesium-viewer-shell">
      <div ref={cesiumContainerRef} className="cesium-container" />

      {location && (
        <>
          <div className="map-top-left-overlay">
            <LayerManager
              layers={layers}
              isOpen={layerPanelOpen}
              dataOrigin={areaSummary?.dataOrigin ?? null}
              buildingCounts={buildingCounts}
              infraCounts={infraCounts}
              filters={filters}
              onToggleOpen={() => setLayerPanelOpen((o) => !o)}
              onToggleLayer={handleToggleLayer}
              onToggleBuildingCategory={handleToggleBuildingCategory}
              onToggleInfraCategory={handleToggleInfraCategory}
              onClearFilters={handleClearFilters}
            />
          </div>

          <BuildingSearch
            buildings={loadedBuildings}
            activeProviderLabel={sceneMetaRef.current.activeProviderLabel}
            externalTilesetActive={Boolean(diagnostics?.externalTilesetActive)}
            layerPanelOpen={layerPanelOpen}
            onSelectBuilding={handleSelectSearchResult}
          />

          {infrastructureOpen && (
            <InfrastructurePanel
              counts={infraCounts}
              selected={filters.infraCategories}
              onToggle={handleToggleInfraCategory}
              onClose={() => onCloseInfrastructure?.()}
            />
          )}

          <MapControls
            isFullscreen={isFullscreen}
            isTilted3D={isTilted3D}
            loadingData={loadingData}
            activePreset={activePreset}
            diagnosticsOpen={diagnosticsOpen}
            trafficOpen={trafficPanelOpen}
            environmentOpen={environmentPanelOpen}
            disasterOpen={disasterPanelOpen}
            onZoomIn={handleZoomIn}
            onZoomOut={handleZoomOut}
            onResetCamera={handleResetCamera}
            onResetNorth={handleResetNorth}
            getHeadingDeg={() => cameraCtrlRef.current?.getState().headingDeg ?? 0}
            onResetOrientation={() => cameraCtrlRef.current?.resetOrientation()}
            onTiltBy={(deg) => cameraCtrlRef.current?.tiltBy(deg)}
            onToggleTilt={handleToggleTilt}
            onToggleFullscreen={handleToggleFullscreen}
            onLoadCurrentView={handleLoadCurrentView}
            onSelectPreset={handleSelectPreset}
            onToggleDiagnostics={() => setDiagnosticsOpen((o) => !o)}
          />

          {selectedFeature && (
            <FeatureInspector feature={selectedFeature} onClear={clearSelection} />
          )}

          {trafficPanelOpen && traffic && (
            <TrafficPanel
              traffic={traffic}
              areaData={areaDataRef.current}
              locationName={location?.name ?? null}
              onClose={() => onToggleTrafficPanel?.()}
              onOpenAnalytics={() => onOpenTrafficAnalytics?.()}
              onFocusCoords={handleFocusTrafficCoords}
            />
          )}

          {environmentPanelOpen && environment && (
            <EnvironmentPanel
              environment={environment}
              locationName={location?.name ?? null}
              onClose={() => onToggleEnvironmentPanel?.()}
              onOpenAnalytics={() => onOpenEnvironmentAnalytics?.()}
              onFocusCoords={handleFocusTrafficCoords}
            />
          )}

          {disasterPanelOpen && disaster && (
            <DisasterPanel
              disaster={disaster}
              flood={flood}
              fire={fire}
              earthquake={earthquake}
              locationName={location?.name ?? null}
              onClose={() => onToggleDisasterPanel?.()}
              onFocusCoords={handleFocusTrafficCoords}
              onComputeFloodExposure={handleComputeFloodExposure}
              onPrepareFireGrid={handlePrepareFireGrid}
              onComputeFireExposure={handleComputeFireExposure}
              onPrepareEarthquakeGrid={handlePrepareEarthquakeGrid}
              onSelectBuildingId={handleSelectFloodBuildingId}
            />
          )}

          {diagnosticsOpen && (
            <DiagnosticsPanel
              diagnostics={diagnostics}
              cameraTelemetry={cameraTelemetry}
              inputTelemetry={inputTelemetry}
              webglRenderer={webglRenderer}
              renderError={viewerError}
              qualityMode={qualityMode}
              onChangeQualityMode={handleChangeQualityMode}
              onClose={() => setDiagnosticsOpen(false)}
            />
          )}

          {(loadingData || dataError || areaSummary) && (
            <div className="map-status-strip">
              {loadingData && (
                <span className="map-status-chip loading">
                  Streaming global 3D tiles…
                </span>
              )}
              {!loadingData && dataError && (
                <span className="map-status-chip error" role="alert">
                  <AlertTriangle size={12} />
                  {dataError}
                </span>
              )}
              {!loadingData && !dataError && areaSummary && diagnostics && (
                <span
                  className="map-status-chip"
                  data-testid="building-stats-chip"
                >
                  <MapPin size={12} color="var(--accent)" />
                  {activeProviderStateRef.current.id === "reearth_buildings" ? (
                    <>
                      Re:Earth Buildings (3D Tiles 1.1) · {activeProviderStateRef.current.loadedTiles} tiles · Overture + OSM (no duplicates)
                    </>
                  ) : diagnostics.externalTilesetActive ? (
                    <>
                      {sceneMetaRef.current.activeProviderLabel} · {activeProviderStateRef.current.loadedTiles} tiles (procedural extrusions hidden)
                    </>
                  ) : diagnostics.received > 0 ? (
                    <>
                      {diagnostics.visible}/{diagnostics.received} 3D buildings ({diagnostics.realHeight} real / {diagnostics.estimatedHeight} est.) · {areaSummary.areaKm2.toFixed(1)} km² ·{" "}
                      {activeProviderStateRef.current.loadedTiles} tiles ·{" "}
                      {areaSummary.dataOrigin === "cache" ? "cache" : "live"}
                    </>
                  ) : (
                    <>
                      {COVERAGE_STATUS_LABELS[activeProviderStateRef.current.coverageStatus]} · 0 mapped buildings
                    </>
                  )}
                </span>
              )}
            </div>
          )}
        </>
      )}

      {!location && (
        <div className="viewer-overlay-center" role="region" aria-label="No location selected">
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 6 }}>
            <Globe size={18} color="var(--accent)" />
            <h2 style={{ margin: 0, fontSize: 14, fontWeight: 600 }}>
              Select a Location to Initialize the 3D Map
            </h2>
          </div>
          <p className="muted-note" style={{ marginTop: 4 }}>
            TERRAIN is not locked to any single city. Search for any supported city or region to initialize CesiumJS and load real OpenStreetMap 3D layers automatically.
          </p>
          <div style={{ marginTop: 14 }}>
            <button type="button" className="btn btn-primary" onClick={onOpenLocationPicker}>
              <MapPin size={13} />
              Choose Location
            </button>
          </div>
        </div>
      )}

      {location && viewerState === "loading" && (
        <div className="viewer-overlay-center" role="status">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Globe size={18} color="var(--accent)" />
            <strong>Initializing 3D Map for {location.name}</strong>
          </div>
          <p className="muted-note">Preparing CesiumJS globe, imagery, and terrain providers…</p>
        </div>
      )}

      {location && viewerState === "error" && (
        <div className="viewer-overlay-center" role="alert">
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 6 }}>
            <AlertTriangle size={18} color="var(--status-err)" />
            <h2 style={{ margin: 0, fontSize: 14, fontWeight: 600 }}>
              Geographical Viewer Error
            </h2>
          </div>
          <p className="muted-note">{viewerError}</p>
        </div>
      )}
    </div>
  );
}
