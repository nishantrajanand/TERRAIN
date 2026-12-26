import type { City3DProviderId } from "@/geography/cityProviders";

export type QualityProfile = "quality" | "balanced" | "performance";
export type ShadowQuality = "soft" | "hard" | "off";
export type RoadDetailLevel = "minimal" | "standard" | "high";
export type ProviderPreference = "auto" | City3DProviderId;
export type ImageryStyle = "satellite" | "osm";
export type CoverageStatus =
  | "photogrammetric_3d"
  | "detailed_3d_tiles"
  | "procedural_buildings"
  | "terrain_and_imagery_only"
  | "unavailable";

export const COVERAGE_STATUS_LABELS: Record<CoverageStatus, string> = {
  photogrammetric_3d: "Photogrammetric 3D Coverage",
  detailed_3d_tiles: "Detailed 3D Tiles Coverage",
  procedural_buildings: "Procedural Building Coverage",
  terrain_and_imagery_only: "Terrain & Imagery Only",
  unavailable: "Limited / Unavailable Data",
};

export interface QualityPresetParams {
  label: string;
  shadowQuality: ShadowQuality;
  shadowMapSize: number;
  maximumScreenSpaceError: number;
  tileCacheMb: number;
  targetAnisotropy: number;
  fxaaEnabled: boolean;
  maxDpr: number;
  globeSse: number;
  maxBuildingsPerTile: number;
  proceduralFacadeDetail: boolean;
}

/**
 * Tuning presets tailored for 8 GB VRAM / 16 GB RAM GPUs (e.g. RTX 5060 Laptop GPU)
 * while remaining responsive on integrated Intel UHD graphics.
 */
export const QUALITY_PRESETS: Record<QualityProfile, QualityPresetParams> = {
  quality: {
    label: "Quality",
    shadowQuality: "soft",
    shadowMapSize: 2048,
    maximumScreenSpaceError: 4,
    tileCacheMb: 1024,
    targetAnisotropy: 16,
    fxaaEnabled: true,
    maxDpr: 2.0,
    globeSse: 0.95,
    maxBuildingsPerTile: 1600,
    proceduralFacadeDetail: true,
  },
  balanced: {
    label: "Balanced",
    shadowQuality: "soft",
    shadowMapSize: 2048,
    maximumScreenSpaceError: 10,
    tileCacheMb: 512,
    targetAnisotropy: 8,
    fxaaEnabled: true,
    maxDpr: 1.5,
    globeSse: 1.2,
    maxBuildingsPerTile: 1200,
    proceduralFacadeDetail: true,
  },
  performance: {
    label: "Performance",
    shadowQuality: "off",
    shadowMapSize: 1024,
    maximumScreenSpaceError: 20,
    tileCacheMb: 256,
    targetAnisotropy: 4,
    fxaaEnabled: false,
    maxDpr: 1.0,
    globeSse: 2.0,
    maxBuildingsPerTile: 600,
    proceduralFacadeDetail: false,
  },
};

export interface RenderingSettings {
  preferredProvider: ProviderPreference;
  imageryStyle: ImageryStyle;
  terrainEnabled: boolean;
  qualityProfile: QualityProfile;
  shadowQuality: ShadowQuality;
  maximumScreenSpaceError: number;
  proceduralFacadeDetail: boolean;
  roadMarkingsEnabled?: boolean;
  roadDetailLevel?: RoadDetailLevel;
}

export interface LiveRenderingTelemetry {
  activeProviderId: City3DProviderId;
  activeProviderLabel: string;
  providerStatus:
    | "active"
    | "fallback"
    | "not_configured"
    | "loading"
    | "error"
    | "quota_exceeded";
  coverageStatus: CoverageStatus;
  photorealisticCoverage: "available" | "unavailable" | "not_configured";
  fallbackReason: string | null;
  providerMessage: string | null;
  imageryProvider: string;
  terrainProvider: string;
  tilesetStatus: string;
  loadedTiles: number;
  tileErrors: number;
  buildingCount: number | null;
  realHeightCount: number | null;
  estimatedHeightCount: number | null;
  renderedCountAvailable?: boolean;
  metadataBuildingCount?: number;
  proceduralSuppressed?: boolean;
  estimatedVramMb: number | null;
  qualityMode: QualityProfile;
  gpuRenderer: string | null;
  jsHeapUsedMb: number | null;
  jsHeapLimitMb: number | null;
  renderError: string | null;
}

const STORAGE_KEY = "mirror.rendering_settings.v1";

export const DEFAULT_RENDERING_SETTINGS: RenderingSettings = {
  preferredProvider: "auto",
  imageryStyle: "satellite",
  terrainEnabled: true,
  qualityProfile: "balanced",
  shadowQuality: "soft",
  maximumScreenSpaceError: QUALITY_PRESETS.balanced.maximumScreenSpaceError,
  proceduralFacadeDetail: QUALITY_PRESETS.balanced.proceduralFacadeDetail,
  roadMarkingsEnabled: true,
  roadDetailLevel: "standard",
};

const VALID_PROVIDERS: ProviderPreference[] = [
  "auto",
  "google_3d_tiles",
  "custom_3d_tiles",
  "cesium_osm_buildings",
  "reearth_buildings",
  "local_gltf",
  "osm_extrusion",
];

export function readRenderingSettings(): RenderingSettings {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_RENDERING_SETTINGS;
    const parsed = JSON.parse(raw) as Partial<RenderingSettings> & { qualityProfile?: string };
    const preferredProvider = VALID_PROVIDERS.includes(
      parsed.preferredProvider as ProviderPreference,
    )
      ? (parsed.preferredProvider as ProviderPreference)
      : "auto";
    const imageryStyle: ImageryStyle = parsed.imageryStyle === "osm" ? "osm" : "satellite";
    const terrainEnabled =
      typeof parsed.terrainEnabled === "boolean"
        ? parsed.terrainEnabled
        : DEFAULT_RENDERING_SETTINGS.terrainEnabled;
    let qualityProfile: QualityProfile = DEFAULT_RENDERING_SETTINGS.qualityProfile;
    const rawProfile = parsed.qualityProfile as string | undefined;
    if (rawProfile === "quality" || rawProfile === "high") {
      qualityProfile = "quality";
    } else if (rawProfile === "performance") {
      qualityProfile = "performance";
    } else if (rawProfile === "balanced") {
      qualityProfile = "balanced";
    }
    const shadowQuality: ShadowQuality =
      parsed.shadowQuality === "off" || parsed.shadowQuality === "hard"
        ? parsed.shadowQuality
        : "soft";
    const sse = Number(parsed.maximumScreenSpaceError);
    const maximumScreenSpaceError = Number.isFinite(sse)
      ? Math.max(2, Math.min(32, Math.round(sse)))
      : QUALITY_PRESETS[qualityProfile].maximumScreenSpaceError;
    const proceduralFacadeDetail =
      typeof parsed.proceduralFacadeDetail === "boolean"
        ? parsed.proceduralFacadeDetail
        : QUALITY_PRESETS[qualityProfile].proceduralFacadeDetail;
    const roadMarkingsEnabled =
      typeof parsed.roadMarkingsEnabled === "boolean"
        ? parsed.roadMarkingsEnabled
        : true;
    const roadDetailLevel: RoadDetailLevel =
      parsed.roadDetailLevel === "minimal" || parsed.roadDetailLevel === "high"
        ? parsed.roadDetailLevel
        : "standard";

    return {
      preferredProvider,
      imageryStyle,
      terrainEnabled,
      qualityProfile,
      shadowQuality,
      maximumScreenSpaceError,
      proceduralFacadeDetail,
      roadMarkingsEnabled,
      roadDetailLevel,
    };
  } catch {
    return DEFAULT_RENDERING_SETTINGS;
  }
}

export function writeRenderingSettings(settings: RenderingSettings): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  } catch {
    // Ignore storage quota or private-mode failures.
  }
}
