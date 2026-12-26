import type { GeographySourceConfig } from "@/geography/types";
import type { BoundingBox, CameraState, LayerId, LocationResult } from "@/types/geography";

export const DEFAULT_LOAD_RADIUS_KM = 0.85;

export const DEFAULT_LAYER_VISIBILITY: Record<LayerId, boolean> = {
  imagery: true,
  terrain: true,
  buildings: true,
  roads: true,
  railways: true,
  bridges: true,
  tunnels: false,
  parks: true,
  water: true,
  facilities: true,
};

export const LAYER_LABELS: Record<LayerId, string> = {
  imagery: "Base Imagery",
  terrain: "Terrain",
  buildings: "Buildings",
  roads: "Roads",
  railways: "Railways",
  bridges: "Bridges",
  tunnels: "Tunnels",
  parks: "Parks & Green",
  water: "Water Bodies",
  facilities: "Facilities",
};

/**
 * Restrained GIS engineering colors for building categories.
 * Avoids neon/garish colors while clearly distinguishing mapped types.
 */
export const BUILDING_CATEGORY_COLORS: Record<string, string> = {
  residential: "#8fa1b3",
  commercial: "#5b8ab8",
  retail: "#6f98c2",
  office: "#4b79a6",
  industrial: "#9c8573",
  warehouse: "#8c7a6b",
  educational: "#5f9387",
  healthcare: "#b87474",
  civic: "#6d7ba8",
  religious: "#b09665",
  parking: "#7d8590",
  other: "#7c8796",
  unknown: "#9ca3af",
};

export const BUILDING_CATEGORY_LABELS: Record<string, string> = {
  residential: "Residential",
  commercial: "Commercial",
  retail: "Retail",
  office: "Office",
  industrial: "Industrial",
  warehouse: "Warehouse",
  educational: "Educational",
  healthcare: "Healthcare",
  civic: "Civic / Gov",
  religious: "Religious",
  parking: "Parking",
  other: "Other",
  unknown: "Unknown",
};

export const INFRA_CATEGORY_COLORS: Record<string, string> = {
  airport: "#475569",
  railway_station: "#6d28d9",
  bus_station: "#2563eb",
  hospital: "#b91c1c",
  education: "#0f766e",
  power: "#b45309",
  water_infrastructure: "#0369a1",
  waste: "#65a30d",
};

export function getBuildingColorCss(category: string): string {
  return BUILDING_CATEGORY_COLORS[category] ?? BUILDING_CATEGORY_COLORS.unknown;
}

export function getGeographySourceConfig(): GeographySourceConfig {
  const osmUrl =
    import.meta.env.VITE_OSM_TILE_URL?.trim() || "https://tile.openstreetmap.org/";
  const osmAttribution =
    import.meta.env.VITE_OSM_ATTRIBUTION?.trim() || "OpenStreetMap contributors";
  const satUrl = import.meta.env.VITE_SATELLITE_TILE_URL?.trim() || null;
  const satAttribution =
    import.meta.env.VITE_SATELLITE_ATTRIBUTION?.trim() || null;
  const terrainUrl = import.meta.env.VITE_TERRAIN_URL?.trim() || null;
  const googleEnabled =
    import.meta.env.VITE_GOOGLE_3D_TILES_ENABLED?.trim().toLowerCase() === "true";
  const googleKeyPresent = Boolean(
    import.meta.env.VITE_GOOGLE_MAPS_API_KEY?.trim() ||
      import.meta.env.VITE_GOOGLE_MAPS_3D_TILES_API_KEY?.trim(),
  );

  return {
    osmTileUrl: osmUrl,
    osmAttribution,
    satelliteTileUrl: satUrl,
    satelliteAttribution: satAttribution,
    terrainUrl,
    google3DTilesEnabled: googleEnabled && googleKeyPresent,
    defaultCrsEpsg: 4326,
    dataConfigured: Boolean(osmUrl || satUrl),
    sourceLabel: satUrl ? "Satellite XYZ + OSM Vector" : "OpenStreetMap Raster + Overpass",
  };
}

export function computeSafeBBox(
  lat: number,
  lon: number,
  radiusKm = DEFAULT_LOAD_RADIUS_KM,
): BoundingBox {
  const clampedRadius = Math.max(0.3, Math.min(1.8, radiusKm));
  const dLat = clampedRadius / 111.32;
  const cosLat = Math.max(0.15, Math.abs(Math.cos((lat * Math.PI) / 180)));
  const dLon = clampedRadius / (111.32 * cosLat);

  return {
    south: Math.max(-89.5, Number((lat - dLat).toFixed(5))),
    west: Math.max(-179.5, Number((lon - dLon).toFixed(5))),
    north: Math.min(89.5, Number((lat + dLat).toFixed(5))),
    east: Math.min(179.5, Number((lon + dLon).toFixed(5))),
  };
}

export type CameraPresetId =
  | "city_overview"
  | "neighbourhood"
  | "street_level"
  | "top_down";

export interface CameraPresetConfig {
  id: CameraPresetId;
  label: string;
  shortLabel: string;
  rangeM: number;
  pitchDeg: number;
  headingDeg: number;
}

export const CAMERA_PRESETS: CameraPresetConfig[] = [
  {
    id: "city_overview",
    label: "City Overview",
    shortLabel: "City",
    rangeM: 1450,
    pitchDeg: -42,
    headingDeg: 0,
  },
  {
    id: "neighbourhood",
    label: "Neighbourhood (3D)",
    shortLabel: "Block",
    rangeM: 380,
    pitchDeg: -30,
    headingDeg: 22,
  },
  {
    id: "street_level",
    label: "Street Level",
    shortLabel: "Street",
    rangeM: 190,
    pitchDeg: -22,
    headingDeg: 25,
  },
  {
    id: "top_down",
    label: "Top-Down 2D",
    shortLabel: "Top",
    rangeM: 950,
    pitchDeg: -89,
    headingDeg: 0,
  },
];

export const DEFAULT_CAMERA_PRESET: CameraPresetId = "neighbourhood";

export function buildDefaultCamera(location: LocationResult): CameraState {
  // Store target center metadata (range/pitch applied via flyToBoundingSphere).
  return {
    lat: location.lat,
    lon: location.lon,
    height_m: 520,
    heading_deg: 18,
    pitch_deg: -34,
    roll_deg: 0,
  };
}

export function getGoogle3DTilesKey(): string | null {
  const enabled =
    import.meta.env.VITE_GOOGLE_3D_TILES_ENABLED?.trim().toLowerCase() === "true";
  const key =
    import.meta.env.VITE_GOOGLE_MAPS_API_KEY?.trim() ||
    import.meta.env.VITE_GOOGLE_MAPS_3D_TILES_API_KEY?.trim() ||
    "";
  return enabled && key ? key : null;
}
