import { apiRequest } from "@/services/apiClient";
import type {
  ActiveLocationState,
  AreaDataResponse,
  BoundingBox,
  CameraState,
  GeocodeResponse,
  LocationResult,
  ProviderConfigResponse,
} from "@/types/geography";

export function fetchGeographyProviders(): Promise<ProviderConfigResponse> {
  return apiRequest<ProviderConfigResponse>("/geography/providers");
}

export function searchLocations(
  query: string,
  options?: { limit?: number; signal?: AbortSignal },
): Promise<GeocodeResponse> {
  const params = new URLSearchParams({
    q: query,
    limit: String(options?.limit ?? 6),
  });
  return apiRequest<GeocodeResponse>(`/geography/search?${params.toString()}`, {
    signal: options?.signal,
  });
}

export function fetchSavedLocation(): Promise<ActiveLocationState> {
  return apiRequest<ActiveLocationState>("/geography/location");
}

export function saveSelectedLocation(
  location: LocationResult,
  camera?: CameraState | null,
): Promise<ActiveLocationState> {
  return apiRequest<ActiveLocationState>("/geography/location", {
    method: "PUT",
    body: JSON.stringify({ location, camera: camera ?? null }),
  });
}

export function clearSelectedLocation(): Promise<ActiveLocationState> {
  return apiRequest<ActiveLocationState>("/geography/location", {
    method: "DELETE",
  });
}

export function fetchAreaData(
  bbox: BoundingBox,
  options?: {
    maxFeatures?: number;
    forceRefresh?: boolean;
    persistToDb?: boolean;
    signal?: AbortSignal;
  },
): Promise<AreaDataResponse> {
  return apiRequest<AreaDataResponse>("/geography/area-data", {
    method: "POST",
    body: JSON.stringify({
      bbox,
      max_features: options?.maxFeatures ?? 3200,
      force_refresh: options?.forceRefresh ?? false,
      persist_to_db: options?.persistToDb ?? true,
    }),
    signal: options?.signal,
  });
}

export function refreshAreaData(
  bbox: BoundingBox,
  options?: { maxFeatures?: number; signal?: AbortSignal },
): Promise<AreaDataResponse> {
  return apiRequest<AreaDataResponse>("/geography/refresh", {
    method: "POST",
    body: JSON.stringify({
      bbox,
      max_features: options?.maxFeatures ?? 3200,
      force_refresh: true,
      persist_to_db: true,
    }),
    signal: options?.signal,
  });
}

import type {
  BuildingIntelligenceRecord,
  InfrastructureRelation,
} from "@/types/buildingIntelligence";

export function fetchGlobalTile(
  z: number,
  x: number,
  y: number,
  options?: { maxBuildings?: number; signal?: AbortSignal },
): Promise<AreaDataResponse> {
  const params = new URLSearchParams({
    max_buildings: String(options?.maxBuildings ?? 1200),
  });
  return apiRequest<AreaDataResponse>(`/geography/tile/${z}/${x}/${y}?${params.toString()}`, {
    signal: options?.signal,
  });
}

export function inspectBuildingApi(payload: {
  provider: string;
  attribution: string;
  building_id?: string | null;
  osm_id?: number | null;
  name?: string | null;
  coordinates: [number, number];
  polygon?: [number, number][] | null;
  height_m?: number | null;
  height_source?: string | null;
  height_quality?: string | null;
  levels?: number | null;
  levels_quality?: string | null;
  address?: string | null;
  building_type?: string | null;
  roof_info?: Record<string, unknown>;
  raw_tags: Record<string, unknown>;
}): Promise<BuildingIntelligenceRecord> {
  return apiRequest<BuildingIntelligenceRecord>("/geography/buildings/inspect", {
    method: "POST",
    body: JSON.stringify(payload, (_key, value) =>
      typeof value === "bigint" ? value.toString() : value,
    ),
  });
}

export function fetchNearbyInfrastructureApi(payload: {
  building_id?: string | null;
  coordinates: [number, number];
  features: AreaDataResponse["roads"];
  max_radius_m?: number;
  limit_per_layer?: number;
}): Promise<{
  coordinates: [number, number];
  max_radius_m: number;
  total_found: number;
  relations: InfrastructureRelation[];
  cached: boolean;
}> {
  return apiRequest("/geography/buildings/nearby-infrastructure", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
