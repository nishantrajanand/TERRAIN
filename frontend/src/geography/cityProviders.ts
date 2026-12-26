export type City3DProviderId =
  | "google_3d_tiles"
  | "cesium_osm_buildings"
  | "reearth_buildings"
  | "custom_3d_tiles"
  | "local_gltf"
  | "osm_extrusion";

export const REEARTH_BUILDINGS_URL = "https://buildings.reearth.land/tileset.json";

export interface City3DProviderStatus {
  id: City3DProviderId;
  label: string;
  priority: number;
  configured: boolean;
  available: boolean;
  requiresKey: boolean;
  photogrammetric: boolean;
  attribution: string;
  coverage: string;
  note: string;
}

export interface City3DProviderConfig {
  /** Selected provider respecting override/preference when available, else best available fallback. */
  selected: City3DProviderId;
  /** True if user requested a specific provider via env or Settings. */
  explicitOverride: boolean;
  /** Set when requested override was unavailable and TERRAIN fell back cleanly. */
  fallbackReason: string | null;
  providers: City3DProviderStatus[];
  googleApiKey: string | null;
  googleViaIon: boolean;
  cesiumIonToken: string | null;
  reearthBuildingsEnabled: boolean;
  customTilesetUrl: string | null;
  localGltfUrl: string | null;
}

const VALID_IDS: City3DProviderId[] = [
  "google_3d_tiles",
  "cesium_osm_buildings",
  "reearth_buildings",
  "custom_3d_tiles",
  "local_gltf",
  "osm_extrusion",
];

/**
 * Completely-free-first 3D city provider architecture:
 * 1. Google Photorealistic 3D Tiles (optional — only when key & flag explicitly configured)
 * 2. Custom Cesium 3D Tiles (optional — user-provided free detailed tileset.json)
 * 3. Cesium OSM Buildings (optional — free community account token, 15 GB/mo non-commercial)
 * 4. OpenFreeMap Global 3D (DEFAULT FREE WINNER — keyless, crisp facades, setbacks, inspector, Esri + Terrarium)
 * 5. Re:Earth Buildings (FREE, NO KEY — selectable 3D Tiles 1.1 Overture + OSM horizon massing)
 * 6. Local GLB/glTF city model (optional — user-provided local asset)
 */
export function getCity3DProviders(
  preferredOverride?: "auto" | City3DProviderId,
): City3DProviderConfig {
  const googleFlagRaw = import.meta.env.VITE_GOOGLE_3D_TILES_ENABLED?.trim().toLowerCase();
  const googleEnabled = googleFlagRaw === "true";
  const googleKeyRaw =
    import.meta.env.VITE_GOOGLE_MAPS_API_KEY?.trim() ||
    import.meta.env.VITE_GOOGLE_MAPS_3D_TILES_API_KEY?.trim() ||
    "";
  const cesiumIonToken = import.meta.env.VITE_CESIUM_ION_TOKEN?.trim() || null;

  const googleApiKey = googleEnabled && googleKeyRaw ? googleKeyRaw : null;
  const googleViaIon = googleEnabled && !googleApiKey && Boolean(cesiumIonToken);
  const googleConfigured = Boolean(googleApiKey || googleViaIon);

  const customTilesetUrl = import.meta.env.VITE_CUSTOM_3D_TILES_URL?.trim() || null;
  const localGltfUrl = import.meta.env.VITE_LOCAL_GLTF_MODEL_URL?.trim() || null;
  const reearthEnabled =
    import.meta.env.VITE_REEARTH_BUILDINGS_ENABLED?.trim().toLowerCase() !== "false";

  const googleNote = googleApiKey
    ? "Configured via Google Maps Platform Map Tiles API key (verify HTTP referrer restriction)."
    : googleViaIon
      ? "Configured via Cesium ion token."
      : "Optional paid provider — NOT required (set VITE_GOOGLE_3D_TILES_ENABLED=true and key if desired).";

  const providers: City3DProviderStatus[] = [
    {
      id: "google_3d_tiles",
      label: "Google Photorealistic 3D Tiles",
      priority: 1,
      configured: googleConfigured,
      available: googleConfigured,
      requiresKey: true,
      photogrammetric: true,
      attribution: "Google Maps Platform",
      coverage: "2,500+ cities (varies by region)",
      note: googleNote,
    },
    {
      id: "custom_3d_tiles",
      label: "Custom Cesium 3D Tiles",
      priority: 2,
      configured: Boolean(customTilesetUrl),
      available: Boolean(customTilesetUrl),
      requiresKey: false,
      photogrammetric: true,
      attribution: "Configured 3D Tiles dataset",
      coverage: "Depends on supplied tileset.json bounds",
      note: customTilesetUrl
        ? `URL: ${customTilesetUrl}`
        : "Optional — set VITE_CUSTOM_3D_TILES_URL to any free detailed tileset.json.",
    },
    {
      id: "cesium_osm_buildings",
      label: "Cesium OSM Buildings",
      priority: 3,
      configured: Boolean(cesiumIonToken),
      available: Boolean(cesiumIonToken),
      requiresKey: true,
      photogrammetric: false,
      attribution: "© OpenStreetMap contributors / Cesium ion",
      coverage: "Global (OSM footprints & heights)",
      note: cesiumIonToken
        ? "Configured via Cesium ion Community token (15 GB/month free non-commercial)."
        : "Optional — free community account token (15 GB/mo non-commercial, VITE_CESIUM_ION_TOKEN).",
    },
    {
      id: "osm_extrusion",
      label: "OpenFreeMap Global 3D (Procedural)",
      priority: 4,
      configured: true,
      available: true,
      requiresKey: false,
      photogrammetric: false,
      attribution: "© OpenStreetMap contributors · OpenFreeMap / OpenMapTiles",
      coverage: "Global z=14 vector tiles with procedural facades & setbacks",
      note: "Default free keyless winner — glazed facades, roofs, setbacks, inspector & fast loading (not photogrammetry).",
    },
    {
      id: "reearth_buildings",
      label: "Re:Earth Buildings (3D Tiles 1.1)",
      priority: 5,
      configured: reearthEnabled,
      available: reearthEnabled,
      requiresKey: false,
      photogrammetric: false,
      attribution: "Re:Earth Buildings · © OpenStreetMap contributors, Overture Maps Foundation (ODbL)",
      coverage: "Global (Overture Maps + OSM 3D Tiles 1.1, EGM2008 terrain-aligned)",
      note: reearthEnabled
        ? "Selectable free keyless 3D Tiles 1.1 stream (untextured matte Overture + OSM massing; not photogrammetry)."
        : "Disabled via VITE_REEARTH_BUILDINGS_ENABLED=false.",
    },
    {
      id: "local_gltf",
      label: "Local GLB / glTF Model",
      priority: 6,
      configured: Boolean(localGltfUrl),
      available: Boolean(localGltfUrl),
      requiresKey: false,
      photogrammetric: false,
      attribution: "Local asset",
      coverage: "Single site / area of configured GLB model",
      note: localGltfUrl
        ? `Asset: ${localGltfUrl}`
        : "Optional — set VITE_LOCAL_GLTF_MODEL_URL (e.g. /assets/models/site.glb).",
    },
  ];

  const envOverrideRaw = import.meta.env.VITE_CITY_3D_PROVIDER?.trim().toLowerCase() as
    | City3DProviderId
    | undefined;
  const effectiveOverride =
    preferredOverride && preferredOverride !== "auto"
      ? preferredOverride
      : preferredOverride === "auto"
        ? undefined
        : envOverrideRaw;

  const explicitOverride = Boolean(effectiveOverride && VALID_IDS.includes(effectiveOverride));
  let selected: City3DProviderId = "osm_extrusion";
  let fallbackReason: string | null = null;

  if (explicitOverride && effectiveOverride) {
    const match = providers.find((p) => p.id === effectiveOverride);
    if (match && match.available) {
      selected = effectiveOverride;
    } else {
      selected = "osm_extrusion";
      fallbackReason = match
        ? `${match.label} is not configured — falling back to OpenFreeMap Global 3D.`
        : `Requested provider "${effectiveOverride}" is unavailable — falling back to OpenFreeMap Global 3D.`;
    }
  } else {
    const best = providers.find((p) => p.available);
    selected = best ? best.id : "osm_extrusion";
  }

  return {
    selected,
    explicitOverride,
    fallbackReason,
    providers,
    googleApiKey,
    googleViaIon,
    cesiumIonToken,
    reearthBuildingsEnabled: reearthEnabled,
    customTilesetUrl,
    localGltfUrl,
  };
}
