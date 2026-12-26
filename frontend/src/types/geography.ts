export type LayerId =
  | "imagery"
  | "terrain"
  | "buildings"
  | "roads"
  | "railways"
  | "bridges"
  | "tunnels"
  | "parks"
  | "water"
  | "facilities";

export type DataQuality = "real" | "estimated" | "simulated";
export type DataOrigin = "live" | "cache" | "stale_cache" | "database";
export type DatabaseSyncStatus =
  | "saved"
  | "not_configured"
  | "unavailable"
  | "error"
  | "skipped";

export type HeightSource =
  | "osm_height"
  | "osm_levels_estimated"
  | "default_estimated"
  | "3d_tiles_metadata";

export type LayerLoadStatus =
  | "idle"
  | "loading"
  | "ready"
  | "empty"
  | "unavailable"
  | "error";

export interface BoundingBox {
  south: number;
  west: number;
  north: number;
  east: number;
}

export interface CameraState {
  lat: number;
  lon: number;
  height_m: number;
  heading_deg: number;
  pitch_deg: number;
  roll_deg: number;
}

export interface LocationResult {
  id: string;
  name: string;
  display_name: string;
  place_type: string;
  region: string | null;
  country: string | null;
  country_code: string | null;
  lat: number;
  lon: number;
  bbox: BoundingBox | null;
  importance: number | null;
  source: string;
  attribution: string;
}

export interface GeocodeResponse {
  query: string;
  provider: string;
  cached: boolean;
  ambiguous: boolean;
  results: LocationResult[];
  message: string;
  attribution: string;
}

export interface ActiveLocationState {
  location: LocationResult | null;
  camera: CameraState | null;
  selected_at: string | null;
  recent_locations: LocationResult[];
}

export interface BuildingFeature {
  id: string;
  osm_id: number;
  name: string | null;
  category: string;
  building_type: string | null;
  address: string | null;
  polygon: [number, number][];
  center: [number, number];
  height_m: number;
  height_source: HeightSource;
  height_quality: DataQuality;
  levels: number | null;
  levels_quality: DataQuality | null;
  roof_info: Record<string, string>;
  source: string;
  attribution: string;
  last_fetched_at: string | null;
  tags: Record<string, unknown>;
}

export interface VectorFeature {
  id: string;
  osm_id: number;
  osm_type: "way" | "node" | "relation";
  layer:
    | "roads"
    | "railways"
    | "bridges"
    | "tunnels"
    | "parks"
    | "water"
    | "facilities";
  category: string | null;
  geometry_type: "Point" | "LineString" | "Polygon";
  coordinates: [number, number][];
  name: string | null;
  feature_class: string | null;
  surface: string | null;
  lanes: number | null;
  maxspeed: string | null;
  oneway: string | null;
  is_bridge: boolean;
  is_tunnel: boolean;
  railway_usage: string | null;
  electrified: string | null;
  quality: DataQuality;
  source: string;
  attribution: string;
  last_fetched_at: string | null;
  tags: Record<string, unknown>;
}

export interface GeographyLayerMeta {
  id: LayerId;
  label: string;
  available: boolean;
  feature_count: number;
  quality: DataQuality;
  source: string;
  attribution: string;
  note: string | null;
}

export interface DatabaseSyncSummary {
  status: DatabaseSyncStatus;
  persisted: boolean;
  buildings_inserted: number;
  buildings_updated: number;
  infrastructure_inserted: number;
  infrastructure_updated: number;
  message: string;
}

export interface AreaDataResponse {
  bbox: BoundingBox;
  area_km2: number;
  provider: string;
  provider_endpoint: string | null;
  data_origin: DataOrigin;
  cached: boolean;
  truncated: boolean;
  last_fetched_at: string | null;
  buildings: BuildingFeature[];
  roads: VectorFeature[];
  railways: VectorFeature[];
  bridges: VectorFeature[];
  tunnels: VectorFeature[];
  parks: VectorFeature[];
  water: VectorFeature[];
  facilities: VectorFeature[];
  layers: GeographyLayerMeta[];
  building_category_counts: Record<string, number>;
  infrastructure_category_counts: Record<string, number>;
  warnings: string[];
  database_sync: DatabaseSyncSummary | null;
  attribution: string;
}

export interface ProviderConfigResponse {
  default_crs_epsg: number;
  geocoding: {
    provider: string;
    base_url: string;
    min_interval_seconds: number;
    attribution: string;
  };
  imagery: {
    provider: string;
    osm_tile_url: string | null;
    osm_attribution: string;
    satellite_configured: boolean;
    satellite_tile_url: string | null;
    satellite_attribution: string | null;
  };
  terrain: {
    provider: string;
    terrain_url: string | null;
    cesium_ion_configured: boolean;
    fallback: string;
  };
  vector_data: {
    provider: string;
    base_url: string;
    endpoints?: string[];
    max_retries?: number;
    max_area_km2: number;
    attribution: string;
  };
  google_3d_tiles: {
    enabled: boolean;
    configured: boolean;
    required: boolean;
    note: string;
  };
  default_layer_visibility: Record<LayerId, boolean>;
  offline_cache_enabled: boolean;
  cache_ttl_seconds: number;
}

export interface LayerUIState {
  id: LayerId;
  label: string;
  visible: boolean;
  status: LayerLoadStatus;
  featureCount: number;
  countLabel?: string | null;
  quality: DataQuality;
  source: string;
  attribution: string;
  note: string | null;
}

import type { BuildingIntelligenceRecord } from "@/types/buildingIntelligence";

export interface SelectedFeatureInfo {
  id: string;
  layer: LayerId;
  category?: string;
  title: string;
  subtitle: string;
  coordinates: { lat: number; lon: number };
  heightM?: number;
  heightSource?: HeightSource;
  heightQuality?: DataQuality;
  levels?: number | null;
  levelsQuality?: DataQuality | null;
  lastFetchedAt?: string | null;
  source: string;
  attribution: string;
  attributes: Record<string, string>;
  rawTags: Record<string, unknown>;
  intelligence?: BuildingIntelligenceRecord;
}

export interface CursorTelemetry {
  lat: number | null;
  lon: number | null;
  cameraHeightM: number | null;
  headingDeg: number | null;
  pitchDeg: number | null;
}

export interface CategoryFilterState {
  buildingCategories: string[];
  infraCategories: string[];
}
