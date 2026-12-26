/// <reference types="vite/client" />

declare const CESIUM_BASE_URL: string;

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_APP_NAME?: string;
  readonly VITE_OSM_TILE_URL?: string;
  readonly VITE_OSM_ATTRIBUTION?: string;
  readonly VITE_SATELLITE_TILE_URL?: string;
  readonly VITE_SATELLITE_ATTRIBUTION?: string;
  readonly VITE_TERRAIN_URL?: string;
  readonly VITE_CESIUM_ION_TOKEN?: string;
  readonly VITE_REEARTH_BUILDINGS_ENABLED?: string;
  readonly VITE_GOOGLE_3D_TILES_ENABLED?: string;
  readonly VITE_GOOGLE_MAPS_API_KEY?: string;
  readonly VITE_GOOGLE_MAPS_3D_TILES_API_KEY?: string;
  readonly VITE_CUSTOM_3D_TILES_URL?: string;
  readonly VITE_LOCAL_GLTF_MODEL_URL?: string;
  readonly VITE_CITY_3D_PROVIDER?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
