import {
  BUILDING_CATEGORY_LABELS,
  getBuildingColorCss,
  INFRA_CATEGORY_COLORS,
} from "@/geography/config";
import type { RoadDetailLevel } from "@/geography/renderingSettings";
import {
  buildBridgeParapetRibbons,
  buildCrosswalkStripes,
  buildDashedCenterlineRibbons,
  buildDoubleCenterlineRibbons,
  buildEdgeLineRibbons,
  buildJunctionDiscRing,
  buildRibbonPolygonRing,
  detectRoadJunctions,
  findBridgeWaterPiers,
  resolveRoadAsphaltHex,
  resolveRoadWidthM,
  shouldHaveMarkings,
  shouldHaveSidewalk,
} from "@/geography/roadGeometry";
import type {
  AreaDataResponse,
  BuildingFeature,
  CategoryFilterState,
  LayerId,
  SelectedFeatureInfo,
  VectorFeature,
} from "@/types/geography";

export type CesiumModule = typeof import("cesium");

export interface VectorLayerSources {
  roads: import("cesium").CustomDataSource;
  railways: import("cesium").CustomDataSource;
  bridges: import("cesium").CustomDataSource;
  tunnels: import("cesium").CustomDataSource;
  parks: import("cesium").CustomDataSource;
  water: import("cesium").CustomDataSource;
  facilities: import("cesium").CustomDataSource;
}

export interface BuildingPrimitiveGroup {
  solid: import("cesium").Primitive | null;
  roofs: import("cesium").Primitive | null;
  outline: import("cesium").Primitive | null;
  // Step 2.8 batched physical urban surface primitives (managed & disposed alongside buildings).
  waterSurface?: import("cesium").GroundPrimitive | null;
  sidewalks?: import("cesium").GroundPrimitive | null;
  asphalt?: import("cesium").GroundPrimitive | null;
  markings?: import("cesium").GroundPrimitive | null;
  railBallast?: import("cesium").GroundPrimitive | null;
  bridgeDecks?: import("cesium").Primitive | null;
  bridgeParapets?: import("cesium").Primitive | null;
}

export interface FeatureMetadataRecord {
  info: SelectedFeatureInfo;
  isBuilding: boolean;
  isPoint: boolean;
  defaultColorCss: string;
  alpha: number;
}

export interface BuildingRenderDiagnostics {
  activeProvider: string;
  terrainProvider: string;
  imageryProvider: string;
  tilesetStatus: string;
  coverageStatus?: string;
  photorealisticCoverage?: "available" | "unavailable" | "not_configured";
  fallbackReason?: string | null;
  loadedTiles?: number;
  tileErrors?: number;
  estimatedVramMb?: number | null;
  renderMode: "batched_primitive" | "3d_tiles" | "none";
  externalTilesetActive?: boolean;
  renderedCountAvailable?: boolean;
  metadataBuildings?: number;
  proceduralSuppressed?: boolean;
  buildingCountNote?: string | null;
  received: number;
  receivedFromTiles?: number;
  uniqueFromTiles?: number;
  retainedAfterCap?: number;
  filteredOut?: number;
  hiddenByCapOrFilter?: number;
  validGeometry: number;
  converted: number;
  primitivesCreated: number;
  primitivesReady: boolean;
  addedToScene: number;
  visible: number;
  pickedCount: number;
  rejected: number;
  rejectionReasons: Record<string, number>;
  realHeight: number;
  estimatedHeight: number;
  providerNote: string | null;
}

export interface PopulateResult {
  metadata: Map<string, FeatureMetadataRecord>;
  counts: Record<LayerId, number>;
  diagnostics: BuildingRenderDiagnostics;
  primitiveGroup: BuildingPrimitiveGroup;
}

// Restrained, diverse architectural masonry/concrete/plaster palettes (avoids uniform grey/white boxes).
const LOWRISE_FACADE_VARIATIONS = [
  "#d9cfc1", // warm sandstone
  "#ddd6cb", // cream limestone stucco
  "#cfc6b9", // muted travertine
  "#d4beb0", // pale terracotta plaster
  "#c6cbc4", // soft sage concrete
  "#cbcfd3", // cool precast grey
  "#c9bbae", // weathered brick-beige
  "#d6d1c8", // chalk plaster
];

const MIDRISE_FACADE_VARIATIONS = [
  "#c8cdd1", // light architectural concrete
  "#b8c2cc", // cool anodized slate
  "#d0c6b9", // warm precast limestone
  "#bfaead", // muted rose-grey concrete
  "#b6bec2", // mineral grey-blue
  "#c6c0b4", // honed sandstone
];

const ROOF_MATERIAL_TINT: Record<string, string> = {
  metal: "#8d98a3",
  steel: "#7e8a96",
  zinc: "#828e97",
  tile: "#9c624b",
  tiles: "#9c624b",
  slate: "#515b66",
  concrete: "#a9aeb3",
  glass: "#7592ab",
  gravel: "#96948e",
  copper: "#638f80",
};

const ROOF_NEUTRAL_VARIATIONS = [
  "#8f9499", // weathered concrete membrane
  "#7b8085", // mid bitumen flat roof
  "#9a9286", // muted gravel ballast
  "#696e73", // dark tar membrane
  "#8e725c", // warm clay/terracotta tone
];

function shadeHex(hex: string, factor: number): string {
  const clean = hex.replace("#", "");
  if (clean.length !== 6) return hex;
  const r = Math.min(255, Math.max(0, Math.round(parseInt(clean.slice(0, 2), 16) * factor)));
  const g = Math.min(255, Math.max(0, Math.round(parseInt(clean.slice(2, 4), 16) * factor)));
  const b = Math.min(255, Math.max(0, Math.round(parseInt(clean.slice(4, 6), 16) * factor)));
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${b.toString(16).padStart(2, "0")}`;
}

const HIGHRISE_FACADE_VARIATIONS = [
  "#5a7692", // architectural curtain-wall blue-slate
  "#4c647c", // deep steel glass
  "#6f889e", // silver-blue glazing
  "#5b6874", // charcoal tinted glass
  "#77838f", // bronze-anodized aluminum
];

function buildingFacadeColor(b: BuildingFeature): string {
  const rawColour = b.tags?.["building:colour"];
  if (typeof rawColour === "string" && rawColour.trim().length > 0) {
    if (/^#[0-9a-fA-F]{6}$/.test(rawColour.trim())) return rawColour.trim();
  }
  const seed = Math.abs(b.osm_id);
  const area = Number(b.tags?.footprint_area_m2 ?? 0);
  if (b.height_m >= 38) {
    return HIGHRISE_FACADE_VARIATIONS[seed % HIGHRISE_FACADE_VARIATIONS.length];
  }
  if (b.category !== "unknown") {
    return getBuildingColorCss(b.category);
  }
  if (area >= 900 && b.height_m <= 16) {
    return shadeHex("#8e949a", 0.92 + (seed % 5) * 0.04); // Industrial / warehouse slate
  }
  if (b.height_m >= 18) {
    return MIDRISE_FACADE_VARIATIONS[seed % MIDRISE_FACADE_VARIATIONS.length];
  }
  return LOWRISE_FACADE_VARIATIONS[seed % LOWRISE_FACADE_VARIATIONS.length];
}

function resolveRoofColor(
  Cesium: CesiumModule,
  b: BuildingFeature,
  facadeHex: string,
): string {
  const rawColour = b.roof_info?.colour;
  if (typeof rawColour === "string" && rawColour.trim().length > 0) {
    try {
      const parsed = Cesium.Color.fromCssColorString(rawColour.trim());
      if (parsed) return parsed.toCssColorString();
    } catch {
      // Fall back to material/neutral shaded roof cap when OSM roof:colour is non-standard.
    }
  }
  const rawMaterial = String(b.roof_info?.material ?? b.tags?.["roof:material"] ?? "")
    .trim()
    .toLowerCase();
  if (rawMaterial && ROOF_MATERIAL_TINT[rawMaterial]) {
    return ROOF_MATERIAL_TINT[rawMaterial];
  }
  const seed = Math.abs(b.osm_id);
  if (b.height_m >= 38) {
    return seed % 2 === 0 ? "#858d96" : "#6f7780";
  }
  if (b.category === "office" || b.category === "commercial" || b.category === "retail") {
    return "#9fa5ab";
  }
  if (b.height_m <= 11 && seed % 4 === 0) {
    return "#9e6f59"; // Restrained terracotta/clay low-rise variety
  }
  return ROOF_NEUTRAL_VARIATIONS[seed % ROOF_NEUTRAL_VARIATIONS.length] ?? shadeHex(facadeHex, 0.94);
}

function insetPolygonRing(
  ring: [number, number][],
  factor: number,
): [number, number][] {
  let cLon = 0;
  let cLat = 0;
  for (const [lon, lat] of ring) {
    cLon += lon;
    cLat += lat;
  }
  cLon /= ring.length;
  cLat /= ring.length;
  return ring.map(([lon, lat]) => [
    cLon + (lon - cLon) * factor,
    cLat + (lat - cLat) * factor,
  ]);
}

function splitDouble(val: number): [number, number] {
  const hi = Math.fround(val);
  return [hi, val - hi];
}

function createProceduralFacadeAppearance(
  Cesium: CesiumModule,
  refLat: number,
  refLon: number,
  refGroundElevM = 0,
): import("cesium").PerInstanceColorAppearance {
  const origin = Cesium.Cartesian3.fromDegrees(refLon, refLat, refGroundElevM);
  const [hx, lx] = splitDouble(origin.x);
  const [hy, ly] = splitDouble(origin.y);
  const [hz, lz] = splitDouble(origin.z);
  const encoded = {
    high: { x: hx, y: hy, z: hz },
    low: { x: lx, y: ly, z: lz },
  };
  const enu = Cesium.Transforms.eastNorthUpToFixedFrame(origin);

  const east = new Cesium.Cartesian3(enu[0], enu[1], enu[2]);
  const north = new Cesium.Cartesian3(enu[4], enu[5], enu[6]);
  const up = new Cesium.Cartesian3(enu[8], enu[9], enu[10]);

  const f = (n: number) => n.toFixed(6);
  const v3 = (v: { x: number; y: number; z: number }) =>
    `vec3(${f(v.x)}, ${f(v.y)}, ${f(v.z)})`;

  // Sub-millimeter ENU local coordinate projection via EncodedCartesian3 cancellation.
  const vertexShaderSource = `
in vec3 position3DHigh;
in vec3 position3DLow;
in vec3 normal;
in vec4 color;
in float batchId;

out vec3 v_positionEC;
out vec3 v_normalEC;
out vec4 v_color;
out vec3 v_enuPos;
out vec3 v_enuNormal;

const vec3 ORIGIN_HI = ${v3(encoded.high)};
const vec3 ORIGIN_LO = ${v3(encoded.low)};
const vec3 ENU_E = ${v3(east)};
const vec3 ENU_N = ${v3(north)};
const vec3 ENU_U = ${v3(up)};

void main()
{
    vec4 p = czm_computePosition();
    vec3 rel = (position3DHigh - ORIGIN_HI) + (position3DLow - ORIGIN_LO);
    float e = dot(rel, ENU_E);
    float n = dot(rel, ENU_N);
    float u = dot(rel, ENU_U) + (e * e + n * n) * 0.00000007839;

    v_enuPos = vec3(e, n, u);
    v_enuNormal = normalize(vec3(dot(normal, ENU_E), dot(normal, ENU_N), dot(normal, ENU_U)));
    v_positionEC = (czm_modelViewRelativeToEye * p).xyz;
    v_normalEC = czm_normal * normal;
    v_color = color;

    gl_Position = czm_modelViewProjectionRelativeToEye * p;
}
`;

  // Subtle procedural architectural facades (windows, spandrel bands, ground-contact AO).
  // Clearly non-photogrammetric procedural detail applied strictly to vertical walls.
  const fragmentShaderSource = `
in vec3 v_positionEC;
in vec3 v_normalEC;
in vec4 v_color;
in vec3 v_enuPos;
in vec3 v_enuNormal;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

void main()
{
    vec3 positionToEyeEC = -v_positionEC;
    vec3 normalEC = normalize(v_normalEC);
#ifdef FACE_FORWARD
    normalEC = faceforward(normalEC, vec3(0.0, 0.0, 1.0), -normalEC);
#endif

    vec4 baseColor = czm_gammaCorrect(v_color);
    vec3 diffuse = baseColor.rgb;
    float spec = 0.04;
    float shine = 10.0;

    float isWall = 1.0 - smoothstep(0.55, 0.85, abs(v_enuNormal.z));
    if (isWall > 0.05) {
        float h = max(0.0, v_enuPos.z);
        float wallCoord = abs(v_enuNormal.x) > abs(v_enuNormal.y) ? v_enuPos.y : v_enuPos.x;

        // Stronger ground-contact ambient occlusion anchoring buildings onto asphalt/ground.
        float groundAO = mix(0.56, 1.0, smoothstep(0.0, 5.2, h));

        // Subtle concrete/stucco surface micro-grain (breaks up flat plastic planes).
        float microGrain = 0.97 + 0.06 * hash21(floor(vec2(wallCoord, h) * 1.8));

        // Per-block deterministic seed gives neighboring buildings distinct window rhythm & balconies.
        float bldgSeed = hash21(floor(v_enuPos.xy / 18.0));
        float lum = dot(baseColor.rgb, vec3(0.299, 0.587, 0.114));
        float isCurtainWall = 1.0 - smoothstep(0.20, 0.34, lum);
        float isRibbonOffice = smoothstep(0.24, 0.36, lum) * (1.0 - smoothstep(0.42, 0.56, lum));

        float bayWidth = mix(2.7 + bldgSeed * 1.1, 2.3 + bldgSeed * 0.6, isCurtainWall);
        float floorHeight = mix(3.0 + bldgSeed * 0.45, 3.45 + bldgSeed * 0.4, isCurtainWall);
        float floorIdx = floor(h / floorHeight);
        float bayIdx = floor(wallCoord / bayWidth);
        float fy = fract(h / floorHeight);
        float fx = fract(wallCoord / bayWidth);

        // Floor spandrel seam + subtle balcony ledge highlight on mid-rise residential facades.
        float spandrelLine = smoothstep(0.0, 0.08, fy) * smoothstep(1.0, 0.92, fy);
        float isResidential = (1.0 - isCurtainWall) * (1.0 - isRibbonOffice);
        float hasBalcony = step(0.45, bldgSeed) * isResidential * step(3.6, h);
        float balconyBand = smoothstep(0.04, 0.11, fy) * (1.0 - smoothstep(0.11, 0.18, fy)) * hasBalcony;
        float facadeShade = mix(0.86, 1.0, spandrelLine) * (1.0 - 0.12 * balconyBand);

        // Vertical structural mullion accents on curtain walls.
        float mullion = smoothstep(0.0, 0.05, fx) * smoothstep(1.0, 0.95, fx);
        facadeShade *= mix(1.0, mix(0.80, 1.0, mullion), isCurtainWall);

        // Punched residential windows vs horizontal ribbon office windows vs full curtain-wall glazing.
        float punchY = smoothstep(0.26, 0.31, fy) * smoothstep(0.82, 0.77, fy);
        float punchX = smoothstep(0.20 + bldgSeed * 0.05, 0.25 + bldgSeed * 0.05, fx)
                     * smoothstep(0.80 - bldgSeed * 0.05, 0.75 - bldgSeed * 0.05, fx);
        float ribbonY = smoothstep(0.32, 0.37, fy) * smoothstep(0.84, 0.79, fy);
        float ribbonX = smoothstep(0.06, 0.10, fx) * smoothstep(0.94, 0.90, fx);
        float curtainY = smoothstep(0.11, 0.15, fy) * smoothstep(0.93, 0.89, fy);
        float curtainX = smoothstep(0.07, 0.11, fx) * smoothstep(0.93, 0.89, fx);

        float upperWin = mix(punchX * punchY, ribbonX * ribbonY, isRibbonOffice * 0.85);
        upperWin = mix(upperWin, curtainX * curtainY, isCurtainWall);

        // Subtle subtle weathering near roofline (parapet drip shadow).
        // Ground-floor storefront / lobby glazing band (between 0.5 m and 3.4 m).
        float isGround = step(0.45, h) * (1.0 - step(3.4, h));
        float shopWin = smoothstep(0.12, 0.16, fx) * smoothstep(0.88, 0.84, fx) * smoothstep(0.16, 0.24, fy);
        float windowMask = mix(upperWin * step(3.4, h), shopWin * (0.45 + 0.55 * isRibbonOffice + 0.55 * isCurtainWall), isGround);

        // Subtle interior depth / curtain / warm-vs-cool reflection variance.
        float toneSeed = hash21(vec2(bayIdx * 1.13, floorIdx * 1.71));
        vec3 coolGlass = mix(vec3(0.07, 0.11, 0.16), vec3(0.16, 0.23, 0.31), toneSeed);
        vec3 warmInterior = mix(vec3(0.10, 0.11, 0.13), vec3(0.26, 0.24, 0.21), smoothstep(0.76, 0.96, toneSeed));
        vec3 glassTint = mix(warmInterior, coolGlass, 0.45 + 0.55 * isCurtainWall);

        // Darker architectural plinth base band.
        float plinth = mix(0.80, 1.0, smoothstep(2.4, 3.6, h));

        vec3 wallColor = diffuse * facadeShade * plinth * groundAO * microGrain;
        diffuse = mix(wallColor, mix(wallColor, glassTint, mix(0.70, 0.82, isCurtainWall)), windowMask * isWall);
        spec = mix(0.04, mix(0.32, 0.56, isCurtainWall), windowMask * isWall);
        shine = mix(10.0, mix(24.0, 44.0, isCurtainWall), windowMask * isWall);
    }

    czm_materialInput materialInput;
    materialInput.normalEC = normalEC;
    materialInput.positionToEyeEC = positionToEyeEC;
    czm_material material = czm_getDefaultMaterial(materialInput);
    material.diffuse = diffuse;
    material.specular = spec;
    material.shininess = shine;
    material.alpha = baseColor.a;

    out_FragColor = czm_phong(normalize(positionToEyeEC), material, czm_lightDirectionEC);
}
`;

  return new Cesium.PerInstanceColorAppearance({
    flat: false,
    translucent: false,
    closed: true,
    vertexShaderSource,
    fragmentShaderSource,
  });
}

/**
 * Remove consecutive duplicate vertices, validate finite lon/lat bounds,
 * and strip the redundant closing point before calling Cesium.fromDegreesArray.
 */
export function sanitizePolygonRing(
  ring: [number, number][],
): [number, number][] | null {
  if (!Array.isArray(ring) || ring.length < 3) return null;

  const cleaned: [number, number][] = [];
  for (const pt of ring) {
    if (!Array.isArray(pt) || pt.length < 2) continue;
    const lon = Number(pt[0]);
    const lat = Number(pt[1]);
    if (
      !Number.isFinite(lon) ||
      !Number.isFinite(lat) ||
      lon < -180 ||
      lon > 180 ||
      lat < -90 ||
      lat > 90
    ) {
      continue;
    }
    const prev = cleaned[cleaned.length - 1];
    if (
      prev &&
      Math.abs(prev[0] - lon) < 1e-8 &&
      Math.abs(prev[1] - lat) < 1e-8
    ) {
      continue;
    }
    cleaned.push([lon, lat]);
  }

  if (cleaned.length >= 2) {
    const first = cleaned[0];
    const last = cleaned[cleaned.length - 1];
    if (
      Math.abs(first[0] - last[0]) < 1e-8 &&
      Math.abs(first[1] - last[1]) < 1e-8
    ) {
      cleaned.pop();
    }
  }

  return cleaned.length >= 3 ? cleaned : null;
}

function sanitizeLineCoords(
  coords: [number, number][],
): [number, number][] | null {
  if (!Array.isArray(coords) || coords.length < 2) return null;
  const cleaned: [number, number][] = [];
  for (const pt of coords) {
    if (!Array.isArray(pt) || pt.length < 2) continue;
    const lon = Number(pt[0]);
    const lat = Number(pt[1]);
    if (
      !Number.isFinite(lon) ||
      !Number.isFinite(lat) ||
      lon < -180 ||
      lon > 180 ||
      lat < -90 ||
      lat > 90
    ) {
      continue;
    }
    const prev = cleaned[cleaned.length - 1];
    if (
      prev &&
      Math.abs(prev[0] - lon) < 1e-8 &&
      Math.abs(prev[1] - lat) < 1e-8
    ) {
      continue;
    }
    cleaned.push([lon, lat]);
  }
  return cleaned.length >= 2 ? cleaned : null;
}

function buildingToFeatureInfo(b: BuildingFeature): SelectedFeatureInfo {
  const catLabel = BUILDING_CATEGORY_LABELS[b.category] ?? b.category;
  const attrs: Record<string, string> = {
    "OSM ID": String(b.osm_id),
    Category: catLabel,
    "OSM Type": b.building_type ?? "yes",
    Height: `${b.height_m.toFixed(1)} m (${b.height_quality})`,
    "Height Source":
      typeof b.tags?.height_note === "string" && b.tags.height_note.length > 0
        ? b.tags.height_note
        : b.height_source === "osm_height"
          ? "OSM height tag (verified)"
          : b.height_source === "osm_levels_estimated"
            ? "Estimated from building:levels × 3.2 m"
            : "Estimated fallback (footprint-based)",
  };
  if (b.levels !== null) {
    attrs["Floors / Levels"] = `${b.levels} (${b.levels_quality ?? "real"})`;
  }
  if (b.address) {
    attrs["Address"] = b.address;
  }
  if (b.roof_info && Object.keys(b.roof_info).length > 0) {
    attrs["Roof"] = Object.entries(b.roof_info)
      .map(([k, v]) => `${k}: ${v}`)
      .join(", ");
  }

  return {
    id: b.id,
    layer: "buildings",
    category: b.category,
    title: b.name ?? `${catLabel} Building`,
    subtitle:
      b.height_quality === "real"
        ? "Verified OSM height"
        : "Estimated height (not verified)",
    coordinates: { lat: b.center[1], lon: b.center[0] },
    heightM: b.height_m,
    heightSource: b.height_source,
    heightQuality: b.height_quality,
    levels: b.levels,
    levelsQuality: b.levels_quality,
    lastFetchedAt: b.last_fetched_at,
    source: b.source,
    attribution: b.attribution,
    attributes: attrs,
    rawTags: b.tags ?? {},
  };
}

function vectorToFeatureInfo(f: VectorFeature): SelectedFeatureInfo {
  const mid = f.coordinates[Math.floor(f.coordinates.length / 2)] ?? [0, 0];
  const attrs: Record<string, string> = {
    "OSM ID": `${f.osm_type}/${f.osm_id}`,
    Layer: f.layer,
  };
  if (f.category) attrs["Category"] = f.category.replace(/_/g, " ");
  if (f.feature_class && f.feature_class !== f.category) {
    attrs["Class"] = f.feature_class.replace(/_/g, " ");
  }
  if (f.surface) attrs["Surface"] = f.surface;
  if (f.lanes !== null) attrs["Lanes"] = String(f.lanes);
  if (f.maxspeed) attrs["Speed Limit"] = f.maxspeed;
  if (f.oneway) attrs["One-way"] = f.oneway;
  if (f.is_bridge) attrs["Bridge"] = "yes (mapped)";
  if (f.is_tunnel) attrs["Tunnel"] = "yes (mapped)";
  if (f.railway_usage) attrs["Usage"] = f.railway_usage;
  if (f.electrified) attrs["Electrified"] = f.electrified;

  return {
    id: f.id,
    layer: f.layer,
    category: f.category ?? undefined,
    title: f.name ?? `${f.category ?? f.feature_class ?? f.layer}`.replace(/_/g, " "),
    subtitle: `Mapped OSM ${f.geometry_type.toLowerCase()}`,
    coordinates: { lat: mid[1], lon: mid[0] },
    lastFetchedAt: f.last_fetched_at,
    source: f.source,
    attribution: f.attribution,
    attributes: attrs,
    rawTags: f.tags ?? {},
  };
}

export function createVectorLayerSources(Cesium: CesiumModule): VectorLayerSources {
  return {
    roads: new Cesium.CustomDataSource("mirror-roads"),
    railways: new Cesium.CustomDataSource("mirror-railways"),
    bridges: new Cesium.CustomDataSource("mirror-bridges"),
    tunnels: new Cesium.CustomDataSource("mirror-tunnels"),
    parks: new Cesium.CustomDataSource("mirror-parks"),
    water: new Cesium.CustomDataSource("mirror-water"),
    facilities: new Cesium.CustomDataSource("mirror-facilities"),
  };
}

export function disposeBuildingPrimitives(
  viewer: import("cesium").Viewer | null,
  group: BuildingPrimitiveGroup | null,
): void {
  if (!group) return;
  const items: (import("cesium").Primitive | import("cesium").GroundPrimitive | null | undefined)[] = [
    group.waterSurface,
    group.sidewalks,
    group.asphalt,
    group.markings,
    group.railBallast,
    group.bridgeDecks,
    group.bridgeParapets,
    group.solid,
    group.roofs,
    group.outline,
  ];
  for (const p of items) {
    if (!p) continue;
    if (viewer && !viewer.isDestroyed()) {
      try {
        viewer.scene.primitives.remove(p);
      } catch {
        // Ignore if already removed.
      }
    }
    if (!p.isDestroyed()) {
      p.destroy();
    }
  }
}

function matchesFilter(value: string | null | undefined, selected: string[]): boolean {
  if (selected.length === 0) return true;
  if (!value) return false;
  return selected.includes(value);
}

function bumpReason(map: Record<string, number>, key: string): void {
  map[key] = (map[key] ?? 0) + 1;
}

export interface SceneMetadataContext {
  activeProviderLabel: string;
  terrainProviderLabel: string;
  imageryProviderLabel: string;
  tilesetStatus: string;
  coverageStatus?: string;
  providerNote: string | null;
}

export function populateSceneLayers(
  Cesium: CesiumModule,
  viewer: import("cesium").Viewer,
  sources: VectorLayerSources,
  previousBuildings: BuildingPrimitiveGroup | null,
  data: AreaDataResponse,
  visibility: Record<LayerId, boolean>,
  filters: CategoryFilterState | undefined,
  metaCtx: SceneMetadataContext,
  enableShadows = true,
  proceduralFacadeDetail = true,
  sampleGroundHeight?: (lat: number, lon: number) => number,
  suppressBuildings = false,
  roadDetailLevel: RoadDetailLevel = "standard",
  roadMarkingsEnabled = true,
): PopulateResult {
  const metadata = new Map<string, FeatureMetadataRecord>();
  const bFilter = filters?.buildingCategories ?? [];
  const iFilter = filters?.infraCategories ?? [];

  disposeBuildingPrimitives(viewer, previousBuildings);

  (Object.keys(sources) as (keyof VectorLayerSources)[]).forEach((key) => {
    sources[key].entities.suspendEvents();
    sources[key].entities.removeAll();
    sources[key].show = visibility[key];
  });

  const counts: Record<LayerId, number> = {
    imagery: 0,
    terrain: 0,
    buildings: 0,
    roads: 0,
    railways: 0,
    bridges: 0,
    tunnels: 0,
    parks: 0,
    water: 0,
    facilities: 0,
  };

  const rejectionReasons: Record<string, number> = {};
  const diagnostics: BuildingRenderDiagnostics = {
    activeProvider: metaCtx.activeProviderLabel,
    terrainProvider: metaCtx.terrainProviderLabel,
    imageryProvider: metaCtx.imageryProviderLabel,
    tilesetStatus: metaCtx.tilesetStatus,
    coverageStatus: metaCtx.coverageStatus,
    renderMode: suppressBuildings ? "3d_tiles" : "batched_primitive",
    externalTilesetActive: suppressBuildings,
    renderedCountAvailable: !suppressBuildings,
    metadataBuildings: data.buildings.length,
    proceduralSuppressed: suppressBuildings,
    buildingCountNote: suppressBuildings
      ? "Active 3D Tiles provider replaces procedural extrusions and does not expose a unique building count."
      : null,
    received: data.buildings.length,
    receivedFromTiles: data.buildings.length,
    uniqueFromTiles: data.buildings.length,
    retainedAfterCap: data.buildings.length,
    filteredOut: 0,
    hiddenByCapOrFilter: 0,
    validGeometry: 0,
    converted: 0,
    primitivesCreated: 0,
    primitivesReady: false,
    addedToScene: 0,
    visible: 0,
    pickedCount: 0,
    rejected: 0,
    rejectionReasons,
    realHeight: 0,
    estimatedHeight: 0,
    providerNote: metaCtx.providerNote,
  };

  const sidewalkInstances: import("cesium").GeometryInstance[] = [];
  const asphaltInstances: import("cesium").GeometryInstance[] = [];
  const markingInstances: import("cesium").GeometryInstance[] = [];
  const railBallastInstances: import("cesium").GeometryInstance[] = [];
  const waterRibbonInstances: import("cesium").GeometryInstance[] = [];
  const bridgeDeckInstances: import("cesium").GeometryInstance[] = [];
  const bridgeParapetInstances: import("cesium").GeometryInstance[] = [];

  try {
      // Parks & green areas (restrained muted natural green so satellite imagery shows through cleanly)
      for (const park of data.parks) {
        if (!matchesFilter(park.category ?? "park", iFilter)) continue;
        const ring = sanitizePolygonRing(park.coordinates);
        if (!ring) continue;
        try {
          sources.parks.entities.add({
            id: park.id,
            polygon: {
              hierarchy: Cesium.Cartesian3.fromDegreesArray(
                ring.flatMap(([lon, lat]) => [lon, lat]),
              ),
              material: Cesium.Color.fromCssColorString("#4c7354").withAlpha(0.28),
              classificationType: Cesium.ClassificationType.TERRAIN,
            },
          });
          metadata.set(park.id, {
            info: vectorToFeatureInfo(park),
            isBuilding: false,
            isPoint: false,
            defaultColorCss: "#4c7354",
            alpha: 0.28,
          });
          counts.parks += 1;
        } catch {
          // Skip malformed park polygon.
        }
      }

    // Water bodies & waterways (deep calm slate-teal; collect polygons strictly for water-span bridge piers)
    const waterPolygons: [number, number][][] = [];
    for (const w of data.water) {
      if (!matchesFilter("water", iFilter) && !matchesFilter(w.category, iFilter)) continue;
      try {
        if (w.geometry_type === "Polygon") {
          const ring = sanitizePolygonRing(w.coordinates);
          if (!ring) continue;
          waterPolygons.push(ring);
          waterRibbonInstances.push(
            new Cesium.GeometryInstance({
              id: w.id,
              geometry: new Cesium.PolygonGeometry({
                polygonHierarchy: new Cesium.PolygonHierarchy(
                  Cesium.Cartesian3.fromDegreesArray(ring.flatMap(([lon, lat]) => [lon, lat])),
                ),
              }),
              attributes: {
                color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                  Cesium.Color.fromCssColorString("#1f4a63").withAlpha(1.0),
                ),
              },
            }),
          );
        } else {
          const line = sanitizeLineCoords(w.coordinates);
          if (!line) continue;
          const riverW = w.category === "river" ? 16.0 : w.category === "canal" ? 8.5 : 4.5;
          const rRing = buildRibbonPolygonRing(line, riverW, { capSegments: 2 });
          if (!rRing) continue;
          waterRibbonInstances.push(
            new Cesium.GeometryInstance({
              id: w.id,
              geometry: new Cesium.PolygonGeometry({
                polygonHierarchy: new Cesium.PolygonHierarchy(
                  Cesium.Cartesian3.fromDegreesArray(rRing.flatMap(([lon, lat]) => [lon, lat])),
                ),
              }),
              attributes: {
                color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                  Cesium.Color.fromCssColorString("#1f4a63").withAlpha(1.0),
                ),
              },
            }),
          );
        }
        metadata.set(w.id, {
          info: vectorToFeatureInfo(w),
          isBuilding: false,
          isPoint: false,
          defaultColorCss: "#1f4a63",
          alpha: 1.0,
        });
        counts.water += 1;
      } catch {
        // Skip malformed water geometry.
      }
    }

    // Physical road surfaces (sidewalks -> opaque asphalt + junction discs -> lane/crosswalk markings)
    const markingCap = roadDetailLevel === "high" ? 380 : 220;
    let markedRoadsCount = 0;
    const processedRoads: {
      line: [number, number][];
      widthM: number;
      cls: string;
      asphaltHex: string;
      oneway: string | null;
      roadId: string;
    }[] = [];

    for (const road of data.roads) {
      if (!matchesFilter(road.category ?? road.feature_class, iFilter)) continue;
      const cls = String(road.category ?? road.feature_class ?? "").toLowerCase();
      // Never draw maritime ferry routes or aerial cableways as ground asphalt roads.
      if (cls === "ferry" || cls === "aerialway" || cls === "cable_car") continue;
      const line = sanitizeLineCoords(road.coordinates);
      if (!line) continue;
      const { widthM, source: widthSrc } = resolveRoadWidthM(road);
      const asphaltHex = resolveRoadAsphaltHex(cls);
      processedRoads.push({
        line,
        widthM,
        cls,
        asphaltHex,
        oneway: road.oneway ?? null,
        roadId: road.id,
      });
      try {
        if (shouldHaveSidewalk(cls, roadDetailLevel)) {
          const swRing = buildRibbonPolygonRing(line, widthM + (roadDetailLevel === "high" ? 2.6 : 1.9), {
            capSegments: 3,
          });
          if (swRing) {
            sidewalkInstances.push(
              new Cesium.GeometryInstance({
                id: `${road.id}:sidewalk`,
                geometry: new Cesium.PolygonGeometry({
                  polygonHierarchy: new Cesium.PolygonHierarchy(
                    Cesium.Cartesian3.fromDegreesArray(swRing.flatMap(([lon, lat]) => [lon, lat])),
                  ),
                }),
                attributes: {
                  color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                    Cesium.Color.fromCssColorString("#b4afa4").withAlpha(1.0),
                  ),
                },
              }),
            );
          }
        }

        const roadRing = buildRibbonPolygonRing(line, widthM, { capSegments: 3 });
        if (!roadRing) continue;
        asphaltInstances.push(
          new Cesium.GeometryInstance({
            id: road.id,
            geometry: new Cesium.PolygonGeometry({
              polygonHierarchy: new Cesium.PolygonHierarchy(
                Cesium.Cartesian3.fromDegreesArray(roadRing.flatMap(([lon, lat]) => [lon, lat])),
              ),
            }),
            attributes: {
              color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                Cesium.Color.fromCssColorString(asphaltHex).withAlpha(1.0),
              ),
            },
          }),
        );

        // Direction-aware lane markings: double centerlines on two-way major arterials,
        // solid outer edge lines on wide roads, dashed dividers on secondary/tertiary/oneway.
        if (
          roadMarkingsEnabled &&
          roadDetailLevel !== "minimal" &&
          shouldHaveMarkings(cls, widthM) &&
          markedRoadsCount < markingCap
        ) {
          markedRoadsCount += 1;
          const isHighway = cls === "motorway" || cls === "trunk";
          const isMajor = isHighway || cls === "primary";
          const isOneway = road.oneway === "yes" || road.oneway === "-1";

          if (isMajor && !isOneway && widthM >= 9.0) {
            const centerColor = Cesium.Color.fromCssColorString(
              isHighway ? "#d8b95d" : "#d9dce0",
            ).withAlpha(0.84);
            const doubles = buildDoubleCenterlineRibbons(line, 0.22, 0.16);
            doubles.forEach((ring, i) => {
              markingInstances.push(
                new Cesium.GeometryInstance({
                  id: `${road.id}:mk:dc${i}`,
                  geometry: new Cesium.PolygonGeometry({
                    polygonHierarchy: new Cesium.PolygonHierarchy(
                      Cesium.Cartesian3.fromDegreesArray(ring.flatMap(([lon, lat]) => [lon, lat])),
                    ),
                  }),
                  attributes: {
                    color: Cesium.ColorGeometryInstanceAttribute.fromColor(centerColor),
                  },
                }),
              );
            });
          } else {
            const dashColor = Cesium.Color.fromCssColorString("#dcdfe2").withAlpha(0.76);
            const dashes = buildDashedCenterlineRibbons(
              line,
              isHighway ? 6.0 : 4.8,
              isHighway ? 6.0 : 6.8,
              isHighway ? 0.24 : 0.20,
              roadDetailLevel === "high" ? 20 : 10,
            );
            dashes.forEach((ring, dIdx) => {
              markingInstances.push(
                new Cesium.GeometryInstance({
                  id: `${road.id}:mk:${dIdx}`,
                  geometry: new Cesium.PolygonGeometry({
                    polygonHierarchy: new Cesium.PolygonHierarchy(
                      Cesium.Cartesian3.fromDegreesArray(ring.flatMap(([lon, lat]) => [lon, lat])),
                    ),
                  }),
                  attributes: {
                    color: Cesium.ColorGeometryInstanceAttribute.fromColor(dashColor),
                  },
                }),
              );
            });
          }

          if (isMajor && widthM >= 8.0) {
            const edgeColor = Cesium.Color.fromCssColorString("#cbd0d4").withAlpha(0.68);
            buildEdgeLineRibbons(line, widthM, 0.42, 0.15).forEach((ring, i) => {
              markingInstances.push(
                new Cesium.GeometryInstance({
                  id: `${road.id}:mk:ed${i}`,
                  geometry: new Cesium.PolygonGeometry({
                    polygonHierarchy: new Cesium.PolygonHierarchy(
                      Cesium.Cartesian3.fromDegreesArray(ring.flatMap(([lon, lat]) => [lon, lat])),
                    ),
                  }),
                  attributes: {
                    color: Cesium.ColorGeometryInstanceAttribute.fromColor(edgeColor),
                  },
                }),
              );
            });
          }
        }

        const enrichedInfo = vectorToFeatureInfo(road);
        enrichedInfo.attributes["Surface Width"] =
          widthSrc === "osm_width"
            ? `${widthM} m (OSM tag)`
            : widthSrc === "lanes_estimated"
              ? `${widthM} m (est. from ${road.lanes} lanes)`
              : `${widthM} m (est. by class)`;
        if (road.oneway) enrichedInfo.attributes["One-way"] = road.oneway;
        metadata.set(road.id, {
          info: enrichedInfo,
          isBuilding: false,
          isPoint: false,
          defaultColorCss: asphaltHex,
          alpha: 1.0,
        });
        counts.roads += 1;
      } catch {
        // Skip malformed road geometry.
      }
    }

    // Topology-aware junction apron discs & crosswalk stripes at verified 3+/4-way intersections
    const junctions = detectRoadJunctions(processedRoads, roadDetailLevel === "high" ? 260 : 160);
    const junctionKeys = new Set(
      junctions.map((j) => `${Math.round(j.lat / 0.000035)}:${Math.round(j.lon / 0.000035)}`),
    );
    for (let jIdx = 0; jIdx < junctions.length; jIdx++) {
      const j = junctions[jIdx];
      try {
        const disc = buildJunctionDiscRing(j.lon, j.lat, j.maxWidthM * 0.56, 12);
        asphaltInstances.push(
          new Cesium.GeometryInstance({
            id: `jct:${jIdx}:sidewalk`,
            geometry: new Cesium.PolygonGeometry({
              polygonHierarchy: new Cesium.PolygonHierarchy(
                Cesium.Cartesian3.fromDegreesArray(disc.flatMap(([lon, lat]) => [lon, lat])),
              ),
            }),
            attributes: {
              color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                Cesium.Color.fromCssColorString(j.asphaltHex).withAlpha(1.0),
              ),
            },
          }),
        );
      } catch {
        // Skip malformed junction disc.
      }
    }
    if (roadMarkingsEnabled && roadDetailLevel !== "minimal") {
      let cwCount = 0;
      const cwCap = roadDetailLevel === "high" ? 90 : 45;
      const cwColor = Cesium.Color.fromCssColorString("#dcdfe2").withAlpha(0.72);
      for (const pr of processedRoads) {
        if (cwCount >= cwCap) break;
        if (pr.cls !== "primary" && pr.cls !== "secondary" && pr.cls !== "tertiary") continue;
        const startKey = `${Math.round(pr.line[0][1] / 0.000035)}:${Math.round(pr.line[0][0] / 0.000035)}`;
        if (junctionKeys.has(startKey) && pr.line.length >= 2) {
          const stripes = buildCrosswalkStripes(pr.line[0], pr.line[1], pr.widthM, pr.widthM * 0.55 + 2.5);
          if (stripes.length > 0) {
            cwCount += 1;
            stripes.forEach((ring, sIdx) => {
              markingInstances.push(
                new Cesium.GeometryInstance({
                  id: `${pr.roadId}:mk:cw${sIdx}`,
                  geometry: new Cesium.PolygonGeometry({
                    polygonHierarchy: new Cesium.PolygonHierarchy(
                      Cesium.Cartesian3.fromDegreesArray(ring.flatMap(([lon, lat]) => [lon, lat])),
                    ),
                  }),
                  attributes: {
                    color: Cesium.ColorGeometryInstanceAttribute.fromColor(cwColor),
                  },
                }),
              );
            });
          }
        }
      }
    }

    // Railways: crushed-stone ballast ribbon + subtle dark steel line (no garish purple!)
    for (const rail of data.railways) {
      if (!matchesFilter("railway", iFilter) && !matchesFilter(rail.category, iFilter)) continue;
      const line = sanitizeLineCoords(rail.coordinates);
      if (!line) continue;
      try {
        const ballastRing = buildRibbonPolygonRing(line, 3.6, { capSegments: 2 });
        if (ballastRing) {
          railBallastInstances.push(
            new Cesium.GeometryInstance({
              id: `${rail.id}:ballast`,
              geometry: new Cesium.PolygonGeometry({
                polygonHierarchy: new Cesium.PolygonHierarchy(
                  Cesium.Cartesian3.fromDegreesArray(ballastRing.flatMap(([lon, lat]) => [lon, lat])),
                ),
              }),
              attributes: {
                color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                  Cesium.Color.fromCssColorString("#59524a").withAlpha(0.92),
                ),
              },
            }),
          );
        }
        sources.railways.entities.add({
          id: rail.id,
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArray(
              line.flatMap(([lon, lat]) => [lon, lat]),
            ),
            width: 1.5,
            material: Cesium.Color.fromCssColorString("#949ba3").withAlpha(0.9),
            clampToGround: true,
          },
        });
        metadata.set(rail.id, {
          info: vectorToFeatureInfo(rail),
          isBuilding: false,
          isPoint: false,
          defaultColorCss: "#949ba3",
          alpha: 0.9,
        });
        counts.railways += 1;
      } catch {
        // Skip malformed railway.
      }
    }

    // Physical elevated 3D bridge decks + side parapets + conservative piers ONLY inside mapped water polygons
    for (const bridge of data.bridges) {
      if (!matchesFilter("bridge", iFilter)) continue;
      const line = sanitizeLineCoords(bridge.coordinates);
      if (!line) continue;
      const { widthM } = resolveRoadWidthM(bridge);
      const deckWidth = Math.max(6.2, Math.min(18.0, widthM));
      const baseElev = sampleGroundHeight
        ? line.reduce((s, [lon, lat]) => s + sampleGroundHeight(lat, lon), 0) / line.length
        : 0;
      const deckBottom = baseElev + 3.8;
      const deckTop = deckBottom + 1.05;
      try {
        const deckRing = buildRibbonPolygonRing(line, deckWidth, { capSegments: 2 });
        if (deckRing) {
          bridgeDeckInstances.push(
            new Cesium.GeometryInstance({
              id: bridge.id,
              geometry: new Cesium.PolygonGeometry({
                polygonHierarchy: new Cesium.PolygonHierarchy(
                  Cesium.Cartesian3.fromDegreesArray(deckRing.flatMap(([lon, lat]) => [lon, lat])),
                ),
                height: deckBottom,
                extrudedHeight: deckTop,
                vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
                closeTop: true,
                closeBottom: true,
              }),
              attributes: {
                color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                  Cesium.Color.fromCssColorString("#434952"),
                ),
              },
            }),
          );
          const parapets = buildBridgeParapetRibbons(line, deckWidth, 0.55);
          for (let pIdx = 0; pIdx < parapets.length; pIdx++) {
            bridgeParapetInstances.push(
              new Cesium.GeometryInstance({
                id: `${bridge.id}:parapet:${pIdx}`,
                geometry: new Cesium.PolygonGeometry({
                  polygonHierarchy: new Cesium.PolygonHierarchy(
                    Cesium.Cartesian3.fromDegreesArray(parapets[pIdx].flatMap(([lon, lat]) => [lon, lat])),
                  ),
                  height: deckTop,
                  extrudedHeight: deckTop + 0.9,
                  vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
                  closeTop: true,
                  closeBottom: false,
                }),
                attributes: {
                  color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                    Cesium.Color.fromCssColorString("#9ea4ab"),
                  ),
                },
              }),
            );
          }
          // Place structural concrete piers ONLY where the bridge strictly spans mapped water polygons.
          const pierPts = findBridgeWaterPiers(line, waterPolygons, 36.0, 8);
          pierPts.forEach(([plon, plat], k) => {
            const pRing = buildJunctionDiscRing(plon, plat, 1.35, 8);
            const pGround = sampleGroundHeight ? sampleGroundHeight(plat, plon) : 0;
            bridgeParapetInstances.push(
              new Cesium.GeometryInstance({
                id: `${bridge.id}:parapet:${100 + k}`,
                geometry: new Cesium.PolygonGeometry({
                  polygonHierarchy: new Cesium.PolygonHierarchy(
                    Cesium.Cartesian3.fromDegreesArray(pRing.flatMap(([lo, la]) => [lo, la])),
                  ),
                  height: Math.min(pGround - 1.5, deckBottom - 4.0),
                  extrudedHeight: deckBottom,
                  vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
                  closeTop: false,
                  closeBottom: false,
                }),
                attributes: {
                  color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                    Cesium.Color.fromCssColorString("#8a8f95"),
                  ),
                },
              }),
            );
          });
        }
        metadata.set(bridge.id, {
          info: vectorToFeatureInfo(bridge),
          isBuilding: false,
          isPoint: false,
          defaultColorCss: "#434952",
          alpha: 1.0,
        });
        counts.bridges += 1;
      } catch {
        // Skip malformed bridge.
      }
    }

    // Mapped tunnels: restrained faint underground indicator (never bright orange across rooftops!)
    for (const tunnel of data.tunnels ?? []) {
      if (!matchesFilter("tunnel", iFilter)) continue;
      const line = sanitizeLineCoords(tunnel.coordinates);
      if (!line) continue;
      try {
        sources.tunnels.entities.add({
          id: tunnel.id,
          polyline: {
            positions: Cesium.Cartesian3.fromDegreesArray(
              line.flatMap(([lon, lat]) => [lon, lat]),
            ),
            width: 1.6,
            material: new Cesium.PolylineDashMaterialProperty({
              color: Cesium.Color.fromCssColorString("#57534e").withAlpha(0.26),
              dashLength: 10,
            }),
            clampToGround: true,
          },
        });
        metadata.set(tunnel.id, {
          info: vectorToFeatureInfo(tunnel),
          isBuilding: false,
          isPoint: false,
          defaultColorCss: "#57534e",
          alpha: 0.26,
        });
        counts.tunnels += 1;
      } catch {
        // Skip malformed tunnel.
      }
    }

    // Mapped facilities
    for (const fac of data.facilities ?? []) {
      if (fac.coordinates.length !== 1) continue;
      if (!matchesFilter(fac.category, iFilter)) continue;
      const [lon, lat] = fac.coordinates[0];
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
      const hex = INFRA_CATEGORY_COLORS[fac.category ?? ""] ?? "#334155";
      try {
        sources.facilities.entities.add({
          id: fac.id,
          position: Cesium.Cartesian3.fromDegrees(lon, lat, 15),
          point: {
            pixelSize: 9,
            color: Cesium.Color.fromCssColorString(hex),
            outlineColor: Cesium.Color.WHITE,
            outlineWidth: 1.5,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          },
        });
        metadata.set(fac.id, {
          info: vectorToFeatureInfo(fac),
          isBuilding: false,
          isPoint: true,
          defaultColorCss: hex,
          alpha: 1.0,
        });
        counts.facilities += 1;
      } catch {
        // Skip invalid point.
      }
    }
  } finally {
    (Object.keys(sources) as (keyof VectorLayerSources)[]).forEach((key) => {
      sources[key].entities.resumeEvents();
    });
  }

  // When an external 3D Tileset (Re:Earth, Google, Cesium OSM, Custom) is active,
  // skip constructing hidden procedural building geometry to save CPU/RAM/VRAM and avoid duplicate counts.
  const solidInstances: import("cesium").GeometryInstance[] = [];
  const roofInstances: import("cesium").GeometryInstance[] = [];
  const outlineInstances: import("cesium").GeometryInstance[] = [];

  if (!suppressBuildings) {
  for (const b of data.buildings) {
    const ring = sanitizePolygonRing(b.polygon);
    if (!ring) {
      diagnostics.rejected += 1;
      bumpReason(rejectionReasons, "invalid_polygon_ring");
      continue;
    }

    const rawHeight = Number(b.height_m);
    if (!Number.isFinite(rawHeight) || rawHeight <= 0) {
      diagnostics.rejected += 1;
      bumpReason(rejectionReasons, "invalid_height");
      continue;
    }

    diagnostics.validGeometry += 1;
    if (b.height_quality === "real") {
      diagnostics.realHeight += 1;
    } else {
      diagnostics.estimatedHeight += 1;
    }

    if (!matchesFilter(b.category, bFilter)) {
      diagnostics.filteredOut = (diagnostics.filteredOut ?? 0) + 1;
      continue;
    }

    const flat = ring.flatMap(([lon, lat]) => [lon, lat]);
    const isRealHeight = b.height_quality === "real";
    const facadeHex = buildingFacadeColor(b);
    const roofHex = resolveRoofColor(Cesium, b, facadeHex);
    const alpha = 1.0;
    const extrudedHeight = Math.max(3.0, rawHeight);

    // Subtle darker vertical walls vs brighter roof cap gives strong architectural depth.
    // Respect real terrain elevation and MVT render_min_height for true skyscraper setbacks!
    const groundElev = sampleGroundHeight
      ? sampleGroundHeight(b.center[1], b.center[0])
      : 0;
    const minHOffset = Number(b.tags?.min_height_m ?? 0);
    const validMinH = Number.isFinite(minHOffset) && minHOffset > 0 && minHOffset < extrudedHeight - 1.0
      ? minHOffset
      : 0;
    const baseHeight = groundElev + validMinH;
    const topHeight = groundElev + extrudedHeight;
    const footprintAreaM2 = Number(b.tags?.footprint_area_m2 ?? 0);

    try {
      const positions = Cesium.Cartesian3.fromDegreesArray(flat);
      const hierarchy = new Cesium.PolygonHierarchy(positions);

      const wallColor = Cesium.Color.fromCssColorString(shadeHex(facadeHex, 0.94));
      const roofColor = Cesium.Color.fromCssColorString(roofHex);

      solidInstances.push(
        new Cesium.GeometryInstance({
          id: b.id,
          geometry: new Cesium.PolygonGeometry({
            polygonHierarchy: hierarchy,
            height: baseHeight,
            extrudedHeight: topHeight,
            vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
            closeTop: true,
            closeBottom: true,
          }),
          attributes: {
            color: Cesium.ColorGeometryInstanceAttribute.fromColor(wallColor),
          },
        }),
      );

      // Architectural roof geometry variety:
      // 1. Mapped pitched roofs (gabled/hipped/pyramidal) -> 3-tier stepped slope
      // 2. High-rise towers (>= 38 m) -> recessed rooftop mechanical penthouse silhouette
      // 3. Compact low-rise detached houses -> subtle stepped roof cap
      // 4. Flat roofs (default) -> clean +0.05 m parapet cap (zero shadow acne)
      const roofShape = String(b.roof_info?.shape ?? "").toLowerCase();
      const mappedPitched =
        roofShape === "gabled" || roofShape === "hipped" || roofShape === "pyramidal";
      const proceduralLowRisePitched =
        !mappedPitched &&
        validMinH === 0 &&
        extrudedHeight <= 10.5 &&
        footprintAreaM2 > 22 &&
        footprintAreaM2 < 145 &&
        ring.length <= 6 &&
        Math.abs(b.osm_id) % 3 === 0;
      const towerPenthouse =
        extrudedHeight >= 22 && footprintAreaM2 >= 180;

      if (mappedPitched || proceduralLowRisePitched) {
        const stepH = mappedPitched ? 0.65 : 0.42;
        const tiers = [
          { scale: 1.0, z0: topHeight + 0.04, z1: topHeight + stepH, shade: 0.96 },
          { scale: 0.68, z0: topHeight + stepH, z1: topHeight + stepH * 2.0, shade: 1.02 },
          { scale: 0.36, z0: topHeight + stepH * 2.0, z1: topHeight + stepH * 2.8, shade: 1.08 },
        ];
        for (const t of tiers) {
          const tRing = t.scale < 1.0 ? insetPolygonRing(ring, t.scale) : ring;
          const tHierarchy = new Cesium.PolygonHierarchy(
            Cesium.Cartesian3.fromDegreesArray(tRing.flatMap(([lon, lat]) => [lon, lat])),
          );
          roofInstances.push(
            new Cesium.GeometryInstance({
              id: `${b.id}:roof`,
              geometry: new Cesium.PolygonGeometry({
                polygonHierarchy: tHierarchy,
                height: t.z0,
                extrudedHeight: t.z1,
                vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
                closeTop: true,
                closeBottom: false,
              }),
              attributes: {
                color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                  Cesium.Color.fromCssColorString(shadeHex(roofHex, t.shade)),
                ),
              },
            }),
          );
        }
      } else {
        roofInstances.push(
          new Cesium.GeometryInstance({
            id: `${b.id}:roof`,
            geometry: new Cesium.PolygonGeometry({
              polygonHierarchy: hierarchy,
              height: topHeight + 0.04,
              extrudedHeight: topHeight + 0.18,
              vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
              closeTop: true,
              closeBottom: false,
            }),
            attributes: {
              color: Cesium.ColorGeometryInstanceAttribute.fromColor(roofColor),
            },
          }),
        );
        if (towerPenthouse) {
          const phRing = insetPolygonRing(ring, 0.56);
          const phHierarchy = new Cesium.PolygonHierarchy(
            Cesium.Cartesian3.fromDegreesArray(phRing.flatMap(([lon, lat]) => [lon, lat])),
          );
          roofInstances.push(
            new Cesium.GeometryInstance({
              id: `${b.id}:roof`,
              geometry: new Cesium.PolygonGeometry({
                polygonHierarchy: phHierarchy,
                height: topHeight + 0.18,
                extrudedHeight: topHeight + Math.min(7.5, extrudedHeight * 0.07),
                vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
                closeTop: true,
                closeBottom: false,
              }),
              attributes: {
                color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                  Cesium.Color.fromCssColorString(shadeHex(roofHex, 0.84)),
                ),
              },
            }),
          );
        }
      }

      outlineInstances.push(
        new Cesium.GeometryInstance({
          id: `${b.id}:outline`,
          geometry: new Cesium.PolygonOutlineGeometry({
            polygonHierarchy: hierarchy,
            height: baseHeight,
            extrudedHeight: topHeight,
          }),
          attributes: {
            color: Cesium.ColorGeometryInstanceAttribute.fromColor(
              Cesium.Color.fromCssColorString(isRealHeight ? "#1e293b" : "#334155").withAlpha(0.22),
            ),
          },
        }),
      );

      metadata.set(b.id, {
        info: buildingToFeatureInfo(b),
        isBuilding: true,
        isPoint: false,
        defaultColorCss: shadeHex(facadeHex, 0.94),
        alpha,
      });
      diagnostics.converted += 1;
    } catch {
      diagnostics.rejected += 1;
      bumpReason(rejectionReasons, "cesium_geometry_conversion_error");
    }
  }
  }

  let solidPrimitive: import("cesium").Primitive | null = null;
  let roofPrimitive: import("cesium").Primitive | null = null;
  let outlinePrimitive: import("cesium").Primitive | null = null;

  if (solidInstances.length > 0 && !viewer.isDestroyed()) {
    try {
      const shadowMode = enableShadows
        ? Cesium.ShadowMode.ENABLED
        : Cesium.ShadowMode.DISABLED;

      const refLat = (data.bbox.south + data.bbox.north) * 0.5;
      const refLon = (data.bbox.west + data.bbox.east) * 0.5;
      const refElev = sampleGroundHeight ? sampleGroundHeight(refLat, refLon) : 0;
      let solidAppearance: import("cesium").PerInstanceColorAppearance;
      if (proceduralFacadeDetail) {
        try {
          solidAppearance = createProceduralFacadeAppearance(Cesium, refLat, refLon, refElev);
        } catch {
          solidAppearance = new Cesium.PerInstanceColorAppearance({
            flat: false,
            translucent: false,
            closed: true,
          });
        }
      } else {
        solidAppearance = new Cesium.PerInstanceColorAppearance({
          flat: false,
          translucent: false,
          closed: true,
        });
      }

      solidPrimitive = new Cesium.Primitive({
        geometryInstances: solidInstances,
        appearance: solidAppearance,
        shadows: shadowMode,
        asynchronous: true,
        show: visibility.buildings,
      });

      // Disable self-shadowing on flat roof caps to eliminate shadow-map moire acne while
      // solid walls cast soft directional shadows onto ground and neighboring facades.
      roofPrimitive = new Cesium.Primitive({
        geometryInstances: roofInstances,
        appearance: new Cesium.PerInstanceColorAppearance({
          flat: false,
          translucent: false,
          closed: false,
        }),
        shadows: Cesium.ShadowMode.DISABLED,
        asynchronous: true,
        show: visibility.buildings,
      });

      outlinePrimitive = new Cesium.Primitive({
        geometryInstances: outlineInstances,
        appearance: new Cesium.PerInstanceColorAppearance({
          flat: true,
          renderState: { lineWidth: 1 },
        }),
        asynchronous: true,
        show: visibility.buildings,
      });

      viewer.scene.primitives.add(solidPrimitive);
      viewer.scene.primitives.add(roofPrimitive);
      viewer.scene.primitives.add(outlinePrimitive);

      diagnostics.primitivesCreated = 3;
      diagnostics.primitivesReady = Boolean(solidPrimitive.ready);
      diagnostics.addedToScene = solidInstances.length;
      diagnostics.visible = visibility.buildings ? solidInstances.length : 0;
      counts.buildings = solidInstances.length;
    } catch {
      diagnostics.rejected += solidInstances.length;
      diagnostics.converted = 0;
      bumpReason(rejectionReasons, "primitive_mount_error");
      solidPrimitive = null;
      roofPrimitive = null;
      outlinePrimitive = null;
    }
  } else if (!suppressBuildings) {
    diagnostics.renderMode = "none";
  }

  // Mount batched physical surface primitives in strict draw order:
  // water -> sidewalks -> asphalt -> road markings -> rail ballast -> elevated bridge decks/parapets.
  const mountGroundBatch = (
    instances: import("cesium").GeometryInstance[],
    show: boolean,
    translucent = false,
  ): import("cesium").GroundPrimitive | null => {
    if (instances.length === 0 || viewer.isDestroyed()) return null;
    try {
      const gp = new Cesium.GroundPrimitive({
        geometryInstances: instances,
        appearance: new Cesium.PerInstanceColorAppearance({
          flat: true,
          translucent,
        }),
        classificationType: Cesium.ClassificationType.TERRAIN,
        asynchronous: true,
        show,
      });
      viewer.scene.primitives.add(gp);
      return gp;
    } catch {
      return null;
    }
  };

  const mountSolidBatch = (
    instances: import("cesium").GeometryInstance[],
    show: boolean,
    shadows: import("cesium").ShadowMode,
  ): import("cesium").Primitive | null => {
    if (instances.length === 0 || viewer.isDestroyed()) return null;
    try {
      const pr = new Cesium.Primitive({
        geometryInstances: instances,
        appearance: new Cesium.PerInstanceColorAppearance({
          flat: false,
          translucent: false,
          closed: true,
        }),
        shadows,
        asynchronous: true,
        show,
      });
      viewer.scene.primitives.add(pr);
      return pr;
    } catch {
      return null;
    }
  };

  const bridgeShadowMode = enableShadows
    ? Cesium.ShadowMode.ENABLED
    : Cesium.ShadowMode.DISABLED;

  const waterSurface = mountGroundBatch(waterRibbonInstances, visibility.water, false);
  const sidewalks = mountGroundBatch(sidewalkInstances, visibility.roads, false);
  const asphalt = mountGroundBatch(asphaltInstances, visibility.roads, false);
  const markings = mountGroundBatch(markingInstances, visibility.roads && roadMarkingsEnabled, true);
  const railBallast = mountGroundBatch(railBallastInstances, visibility.railways, false);
  const bridgeDecks = mountSolidBatch(bridgeDeckInstances, visibility.bridges, bridgeShadowMode);
  const bridgeParapets = mountSolidBatch(bridgeParapetInstances, visibility.bridges, Cesium.ShadowMode.DISABLED);

  return {
    metadata,
    counts,
    diagnostics,
    primitiveGroup: {
      solid: solidPrimitive,
      roofs: roofPrimitive,
      outline: outlinePrimitive,
      waterSurface,
      sidewalks,
      asphalt,
      markings,
      railBallast,
      bridgeDecks,
      bridgeParapets,
    },
  };
}
