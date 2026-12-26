import type {
  BuildingClassification,
  BuildingIntelligenceRecord,
  BuildingSearchResult,
  ConfidenceStatus,
  IdentifierScheme,
  InfrastructureRelation,
  PropertyProvenance,
  SourceIdentifier,
} from "@/types/buildingIntelligence";
import type { AreaDataResponse, BuildingFeature, VectorFeature } from "@/types/geography";

let sessionIdCounter = 1;

const TAG_CLASS_MAP: Record<string, BuildingClassification> = {
  residential: "residential",
  apartments: "residential",
  apartment: "residential",
  house: "residential",
  detached: "residential",
  semidetached_house: "residential",
  terrace: "residential",
  dormitory: "residential",
  bungalow: "residential",
  cabin: "residential",
  static_caravan: "residential",
  single_family: "residential",
  multifamily: "residential",
  commercial: "commercial",
  office: "commercial",
  retail: "commercial",
  shop: "commercial",
  supermarket: "commercial",
  kiosk: "commercial",
  mall: "commercial",
  hotel: "commercial",
  bank: "commercial",
  restaurant: "commercial",
  cafe: "commercial",
  marketplace: "commercial",
  industrial: "industrial",
  manufacture: "industrial",
  factory: "industrial",
  warehouse: "industrial",
  storage_tank: "industrial",
  silo: "industrial",
  hangar: "industrial",
  school: "educational",
  college: "educational",
  university: "educational",
  kindergarten: "educational",
  education: "educational",
  hospital: "healthcare",
  clinic: "healthcare",
  doctors: "healthcare",
  pharmacy: "healthcare",
  medical: "healthcare",
  government: "government",
  courthouse: "government",
  police: "government",
  fire_station: "government",
  townhall: "government",
  embassy: "government",
  post_office: "government",
  institutional: "institutional",
  civic: "institutional",
  public: "institutional",
  library: "institutional",
  museum: "institutional",
  community_centre: "institutional",
  train_station: "institutional",
  transportation: "institutional",
  church: "institutional",
  cathedral: "institutional",
  chapel: "institutional",
  mosque: "institutional",
  temple: "institutional",
  shrine: "institutional",
  synagogue: "institutional",
  gurdwara: "institutional",
  monastery: "institutional",
  religious: "institutional",
  place_of_worship: "institutional",
  mixed_use: "mixed_use",
  mixed: "mixed_use",
  parking: "other",
  garage: "other",
  garages: "other",
  carport: "other",
  shed: "other",
  greenhouse: "other",
  roof: "other",
  stadium: "other",
};

function parseFiniteNum(raw: unknown): number | null {
  if (raw === null || raw === undefined || typeof raw === "boolean") return null;
  const tok = String(raw).trim().split(/\s+/)[0]?.replace(/,/g, "");
  if (!tok) return null;
  const n = Number(tok);
  return Number.isFinite(n) ? n : null;
}

function parseFloors(raw: unknown): number | null {
  const n = parseFiniteNum(raw);
  if (n === null || n <= 0 || n > 250) return null;
  return Math.round(n);
}

export function extractAddressFromTags(tags: Record<string, unknown>): string | null {
  const street = [tags["addr:housenumber"], tags["addr:street"]]
    .map((x) => (x ? String(x).trim() : ""))
    .filter(Boolean)
    .join(" ");
  const parts = [street, tags["addr:suburb"], tags["addr:city"], tags["addr:postcode"]]
    .map((x) => (x ? String(x).trim() : ""))
    .filter(Boolean);
  return parts.length > 0 ? parts.join(", ") : null;
}

export function calculatePolygonAreaM2(ring?: [number, number][] | null): number | null {
  if (!ring || ring.length < 3) return null;
  const pts =
    ring.length > 1 &&
    ring[0][0] === ring[ring.length - 1][0] &&
    ring[0][1] === ring[ring.length - 1][1]
      ? ring.slice(0, -1)
      : ring;
  if (pts.length < 3) return null;
  const midLat = pts.reduce((s, p) => s + p[1], 0) / pts.length;
  const mPerLon = 111_320 * Math.max(0.05, Math.abs(Math.cos((midLat * Math.PI) / 180)));
  const mPerLat = 110_540;
  let area = 0;
  for (let i = 0; i < pts.length; i++) {
    const a = pts[i];
    const b = pts[(i + 1) % pts.length];
    area += a[0] * mPerLon * (b[1] * mPerLat) - b[0] * mPerLon * (a[1] * mPerLat);
  }
  const val = Math.abs(area) * 0.5;
  return Number.isFinite(val) && val > 0.1 ? Number(val.toFixed(1)) : null;
}

export function classifyBuildingWithEvidence(
  tags: Record<string, unknown>,
  provider = "",
): { classification: BuildingClassification; inferred: boolean; evidence: string | null } {
  const candidates: [string, string][] = [
    ["building:use", String(tags["building:use"] ?? "").trim().toLowerCase()],
    ["building", String(tags["building"] ?? "").trim().toLowerCase()],
    ["amenity", String(tags["amenity"] ?? "").trim().toLowerCase()],
    ["class", String(tags["class"] ?? "").trim().toLowerCase()],
    ["subtype", String(tags["subtype"] ?? "").trim().toLowerCase()],
  ];
  for (const [key, val] of candidates) {
    if (!val || val === "yes" || val === "building" || val === "construction" || val === "proposed" || val === "unknown") {
      continue;
    }
    const mapped = TAG_CLASS_MAP[val];
    if (mapped) {
      return { classification: mapped, inferred: true, evidence: `${key}=${val}` };
    }
  }
  if (tags["office"]) {
    return { classification: "commercial", inferred: true, evidence: `office=${String(tags["office"])}` };
  }
  if (tags["shop"]) {
    return { classification: "commercial", inferred: true, evidence: `shop=${String(tags["shop"])}` };
  }
  const bldg = String(tags["building"] ?? "").trim().toLowerCase();
  if (bldg && bldg !== "yes" && bldg !== "building" && bldg !== "construction" && bldg !== "proposed") {
    return { classification: "other", inferred: true, evidence: `building=${bldg}` };
  }
  if (tags["source_layer"] === "openfreemap_building" || provider.toLowerCase().includes("openfreemap")) {
    return { classification: "unknown", inferred: false, evidence: null };
  }
  return { classification: "unknown", inferred: false, evidence: null };
}

export function resolveBuildingIdentifiers(opts: {
  buildingId?: string | null;
  osmId?: number | null;
  rawTags: Record<string, unknown>;
  provider: string;
}): {
  buildingId: string;
  scheme: IdentifierScheme;
  isStable: boolean;
  identifiers: SourceIdentifier[];
} {
  const { rawTags, osmId, provider } = opts;
  const ids: SourceIdentifier[] = [];
  const isOpenFreeMap =
    rawTags["source_layer"] === "openfreemap_building" ||
    provider.toLowerCase().includes("openfreemap");

  const gersId = String(rawTags["gers_id"] ?? "").trim();
  if (gersId) {
    ids.push({ scheme: "overture_gers", value: gersId, label: "Overture GERS ID", stable: true });
  }
  const featId = String(rawTags["feature_id"] ?? "").trim();
  if (featId) {
    ids.push({ scheme: "provider_feature", value: featId, label: "Provider Feature ID", stable: true });
  }
  const rawOsm = rawTags["osm_id"];
  if (osmId && osmId > 0 && !isOpenFreeMap) {
    ids.push({ scheme: "osm", value: String(osmId), label: "OSM ID", stable: true });
  } else if (rawOsm !== undefined && rawOsm !== null && String(rawOsm).trim() !== "") {
    ids.push({ scheme: "osm", value: String(rawOsm).trim(), label: "OSM ID", stable: true });
  } else if (osmId && osmId > 0 && isOpenFreeMap) {
    ids.push({
      scheme: "openfreemap_tile",
      value: String(osmId),
      label: "OpenFreeMap Tile Feature ID",
      stable: true,
    });
  }

  if (ids.length > 0) {
    const primary = ids.find((i) => i.scheme === "osm" || i.scheme === "overture_gers") ?? ids[0];
    const prefixMap: Record<IdentifierScheme, string> = {
      osm: "osm",
      overture_gers: "overture",
      provider_feature: "feature",
      openfreemap_tile: "openfreemap",
      session_temporary: "session",
    };
    return {
      buildingId: `${prefixMap[primary.scheme]}:${primary.value}`,
      scheme: primary.scheme,
      isStable: true,
      identifiers: ids,
    };
  }

  const tempVal = `tmp-${sessionIdCounter++}`;
  return {
    buildingId: `session:${tempVal}`,
    scheme: "session_temporary",
    isStable: false,
    identifiers: [
      {
        scheme: "session_temporary",
        value: tempVal,
        label: "Temporary Session ID (source exposes no stable ID)",
        stable: false,
      },
    ],
  };
}

function pointToSegmentDistM(
  px: number,
  py: number,
  ax: number,
  ay: number,
  bx: number,
  by: number,
): number {
  const dx = bx - ax;
  const dy = by - ay;
  const lenSq = dx * dx + dy * dy;
  if (lenSq <= 1e-12) return Math.hypot(px - ax, py - ay);
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function pointInRing(px: number, py: number, ring: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    const intersect = yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi || 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

function distanceToVectorFeatureM(
  originLon: number,
  originLat: number,
  feat: VectorFeature,
): { distanceM: number; contains: boolean } {
  const coords = feat.coordinates;
  if (!coords || coords.length === 0) return { distanceM: Infinity, contains: false };
  const mPerLon = 111_320 * Math.max(0.05, Math.abs(Math.cos((originLat * Math.PI) / 180)));
  const mPerLat = 110_540;
  const pts: [number, number][] = coords.map(([lo, la]) => [
    (lo - originLon) * mPerLon,
    (la - originLat) * mPerLat,
  ]);
  if (feat.geometry_type === "Point") {
    return { distanceM: Math.hypot(pts[0][0], pts[0][1]), contains: false };
  }
  if (feat.geometry_type === "Polygon" && pts.length >= 3 && pointInRing(0, 0, pts)) {
    return { distanceM: 0, contains: true };
  }
  let best = Infinity;
  for (let i = 0; i < pts.length - 1; i++) {
    const d = pointToSegmentDistM(0, 0, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]);
    if (d < best) best = d;
  }
  if (feat.geometry_type === "Polygon" && pts.length >= 3) {
    const last = pts[pts.length - 1];
    const first = pts[0];
    if (last[0] !== first[0] || last[1] !== first[1]) {
      const d = pointToSegmentDistM(0, 0, last[0], last[1], first[0], first[1]);
      if (d < best) best = d;
    }
  }
  return { distanceM: best, contains: false };
}

export function computeNearbyInfrastructure(
  originLon: number,
  originLat: number,
  areaData: AreaDataResponse | null | undefined,
  opts?: {
    buildingOsmId?: number | null;
    maxRadiusM?: number;
    limitPerLayer?: number;
  },
): InfrastructureRelation[] {
  if (!areaData) return [];
  const maxRadiusM = opts?.maxRadiusM ?? 250;
  const limitPerLayer = opts?.limitPerLayer ?? 4;
  const buildingOsmId = opts?.buildingOsmId ?? null;

  const layers: {
    key: "roads" | "railways" | "bridges" | "water" | "facilities" | "parks";
    items: VectorFeature[];
  }[] = [
    { key: "roads", items: areaData.roads ?? [] },
    { key: "railways", items: areaData.railways ?? [] },
    { key: "bridges", items: areaData.bridges ?? [] },
    { key: "water", items: areaData.water ?? [] },
    { key: "facilities", items: areaData.facilities ?? [] },
    { key: "parks", items: areaData.parks ?? [] },
  ];

  const out: InfrastructureRelation[] = [];
  for (const { key, items } of layers) {
    const bucket: InfrastructureRelation[] = [];
    for (const feat of items) {
      const { distanceM, contains } = distanceToVectorFeatureM(originLon, originLat, feat);
      if (!Number.isFinite(distanceM) || distanceM > maxRadiusM) continue;

      const sameOsm = buildingOsmId !== null && feat.osm_id === buildingOsmId && feat.osm_id > 0;
      let relationship: InfrastructureRelation["relationship"] = "nearby";
      let reason = `Spatial proximity within ${Math.round(maxRadiusM)} m.`;
      if (sameOsm) {
        relationship = "directly_connected";
        reason = "Shared source OSM identifier.";
      } else if (contains && (key === "facilities" || key === "parks")) {
        relationship = "directly_connected";
        reason = `Building location lies within mapped ${key} polygon.`;
      } else if (key === "roads") {
        reason = "Proximity only — physical road access not verified in source data.";
      }

      const mid = feat.coordinates[Math.floor(feat.coordinates.length / 2)];
      bucket.push({
        id: feat.id,
        osm_id: feat.osm_id > 0 ? feat.osm_id : null,
        layer: key,
        category: feat.category,
        name: feat.name,
        distance_m: Number(distanceM.toFixed(1)),
        relationship,
        relationship_reason: reason,
        source: feat.source,
        center: [mid[0], mid[1]],
      });
    }
    bucket.sort((a, b) => {
      if (a.relationship !== b.relationship) {
        return a.relationship === "directly_connected" ? -1 : 1;
      }
      return a.distance_m - b.distance_m;
    });
    out.push(...bucket.slice(0, limitPerLayer));
  }
  return out;
}

export function buildBuildingIntelligence(opts: {
  provider: string;
  attribution: string;
  buildingId?: string | null;
  osmId?: number | null;
  name?: string | null;
  coordinates: [number, number];
  polygon?: [number, number][] | null;
  heightM?: number | null;
  heightSource?: string | null;
  levels?: number | null;
  levelsQuality?: string | null;
  address?: string | null;
  buildingType?: string | null;
  roofInfo?: Record<string, unknown>;
  rawTags: Record<string, unknown>;
  areaData?: AreaDataResponse | null;
  maxRadiusM?: number;
}): BuildingIntelligenceRecord {
  const tags = { ...(opts.rawTags ?? {}) };
  const provider = opts.provider || "Unknown Provider";
  const isReearth =
    provider.toLowerCase().includes("re:earth") ||
    provider.toLowerCase().includes("overture");
  const isOpenFreeMap =
    tags["source_layer"] === "openfreemap_building" ||
    provider.toLowerCase().includes("openfreemap");

  const resolved = resolveBuildingIdentifiers({
    buildingId: opts.buildingId,
    osmId: opts.osmId,
    rawTags: tags,
    provider,
  });

  const nameRaw = opts.name ?? tags["name"];
  const name = nameRaw ? String(nameRaw).trim() : null;
  const addr = opts.address ?? extractAddressFromTags(tags);

  const clsRes = classifyBuildingWithEvidence(tags, provider);

  const hRaw =
    opts.heightM ??
    parseFiniteNum(tags["height"] ?? tags["source_height"] ?? tags["render_height"]);
  let heightM: number | null = null;
  let heightProv: PropertyProvenance;
  if (hRaw !== null && hRaw > 0) {
    heightM = Number(hRaw.toFixed(1));
    if (
      opts.heightSource === "osm_height" ||
      (!isReearth && !isOpenFreeMap && tags["height"] !== undefined && tags["height"] !== null)
    ) {
      heightProv = {
        value: heightM,
        unit: "m",
        source: "OpenStreetMap",
        status: "VERIFIED",
        note: "Explicitly tagged OSM height.",
      };
    } else if (isReearth) {
      const method = String(tags["height_method"] ?? "").trim();
      heightProv = {
        value: heightM,
        unit: "m",
        source: "Re:Earth 3D Tiles / Overture Maps",
        status: "ESTIMATED",
        note: method
          ? `3D Tiles metadata (height_method=${method}) — not independently surveyed.`
          : "3D Tiles metadata height — source survey accuracy unverified.",
      };
    } else {
      heightProv = {
        value: heightM,
        unit: "m",
        source: provider,
        status: "ESTIMATED",
        note: String(tags["height_note"] ?? "Estimated height (no verified survey measurement)."),
      };
    }
  } else {
    heightProv = { value: null, unit: "m", source: "Unavailable", status: "UNAVAILABLE" };
  }

  const explicitLevels = parseFloors(tags["building:levels"] ?? tags["num_floors"]);
  let floors: number | null = null;
  let floorsProv: PropertyProvenance;
  if (explicitLevels !== null) {
    floors = explicitLevels;
    floorsProv = {
      value: floors,
      unit: "floors",
      source: tags["building:levels"] !== undefined ? "OpenStreetMap" : provider,
      status: "VERIFIED",
      note: "Directly tagged floor count.",
    };
  } else if (opts.levels && opts.levels > 0 && opts.levelsQuality === "real") {
    floors = opts.levels;
    floorsProv = { value: floors, unit: "floors", source: provider, status: "VERIFIED" };
  } else if (opts.levels && opts.levels > 0) {
    floors = opts.levels;
    floorsProv = {
      value: floors,
      unit: "floors",
      source: "Derived from estimated height",
      status: "ESTIMATED",
      note: "Estimated via height ÷ 3.2 m (not a mapped floor count).",
    };
  } else {
    floorsProv = { value: null, unit: "floors", source: "Unavailable", status: "UNAVAILABLE" };
  }

  const minH = parseFiniteNum(tags["min_height"] ?? tags["min_height_m"] ?? tags["render_min_height"]);
  const minHeightM = minH !== null && minH >= 0 ? Number(minH.toFixed(1)) : null;

  const elev = parseFiniteNum(tags["ground_elev"]);
  const groundElevM = elev !== null ? Number(elev.toFixed(2)) : null;

  let areaM2 = calculatePolygonAreaM2(opts.polygon);
  if (areaM2 === null) {
    const tagArea = parseFiniteNum(tags["footprint_area_m2"]);
    if (tagArea !== null && tagArea > 0) areaM2 = Number(tagArea.toFixed(1));
  }

  const roofInfo = opts.roofInfo ?? {};
  const roofShape = String(roofInfo["shape"] ?? tags["roof:shape"] ?? "").trim() || null;
  const roofMaterial = String(roofInfo["material"] ?? tags["roof:material"] ?? "").trim() || null;
  const roofColour = String(roofInfo["colour"] ?? tags["roof:colour"] ?? "").trim() || null;
  const hasRoof = Boolean(roofShape || roofMaterial || roofColour);

  const provenance: Record<string, PropertyProvenance> = {
    name: name
      ? { value: name, source: provider, status: "VERIFIED" }
      : { value: null, source: "Unavailable", status: "UNAVAILABLE" },
    address: addr
      ? { value: addr, source: provider, status: "VERIFIED" }
      : { value: null, source: "Unavailable", status: "UNAVAILABLE" },
    classification:
      clsRes.classification !== "unknown"
        ? {
            value: clsRes.classification,
            source: provider,
            status: "DERIVED",
            note: clsRes.evidence ? `Inferred from ${clsRes.evidence}` : "Inferred from source tags.",
          }
        : {
            value: "unknown",
            source: "Unavailable",
            status: "UNAVAILABLE",
            note: "No semantic classification tag in source metadata.",
          },
    height_m: heightProv,
    floors: floorsProv,
    min_height_m:
      minHeightM !== null
        ? {
            value: minHeightM,
            unit: "m",
            source: provider,
            status: isReearth || isOpenFreeMap ? "ESTIMATED" : "VERIFIED",
          }
        : { value: null, unit: "m", source: "Unavailable", status: "UNAVAILABLE" },
    ground_elevation_m:
      groundElevM !== null
        ? {
            value: groundElevM,
            unit: "m",
            source: provider,
            status: "ESTIMATED",
            note: isReearth
              ? "EGM2008 geoid elevation reported by 3D Tiles."
              : "Source-reported ground elevation.",
          }
        : { value: null, unit: "m", source: "Unavailable", status: "UNAVAILABLE" },
    footprint_area_m2:
      areaM2 !== null
        ? {
            value: areaM2,
            unit: "m²",
            source: "Derived from polygon geometry",
            status: "DERIVED",
            note: "Calculated via local metric shoelace projection.",
          }
        : {
            value: null,
            unit: "m²",
            source: "Unavailable",
            status: "UNAVAILABLE",
            note: "Footprint polygon not exposed by active provider.",
          },
    roof: hasRoof
      ? {
          value: { shape: roofShape, material: roofMaterial, colour: roofColour },
          source: provider,
          status: "VERIFIED",
        }
      : { value: null, source: "Unavailable", status: "UNAVAILABLE" },
  };

  const avail = Object.values(provenance).filter((p) => p.status !== "UNAVAILABLE").length;
  const total = Object.keys(provenance).length;

  const nearby = computeNearbyInfrastructure(opts.coordinates[0], opts.coordinates[1], opts.areaData, {
    buildingOsmId: isOpenFreeMap ? null : opts.osmId ?? null,
    maxRadiusM: opts.maxRadiusM ?? 250,
  });

  const rawType = tags["building"] ?? tags["class"] ?? opts.buildingType;
  const rawSubtype = tags["building:use"] ?? tags["subtype"];

  return {
    building_id: resolved.buildingId,
    id_scheme: resolved.scheme,
    id_is_stable: resolved.isStable,
    name,
    address: addr,
    coordinates: opts.coordinates,
    building_type: rawType ? String(rawType).trim() : null,
    building_subtype: rawSubtype ? String(rawSubtype).trim() : null,
    classification: clsRes.classification,
    classification_inferred: clsRes.inferred,
    classification_evidence: clsRes.evidence,
    height_m: heightM,
    floors,
    min_height_m: minHeightM,
    ground_elevation_m: groundElevM,
    footprint_area_m2: areaM2,
    roof_shape: roofShape,
    roof_material: roofMaterial,
    roof_colour: roofColour,
    provider,
    source_attribution: opts.attribution,
    source_identifiers: resolved.identifiers,
    provenance,
    raw_tags: tags,
    nearby_infrastructure: nearby,
    data_availability_summary: `${avail} of ${total} key attributes available`,
    last_updated_at: new Date().toISOString(),
  };
}

export function searchLoadedBuildings(
  buildings: BuildingFeature[],
  opts: {
    query?: string;
    classification?: BuildingClassification | "" | null;
    provider?: string;
    limit?: number;
  },
): { results: BuildingSearchResult[]; total: number } {
  const q = (opts.query ?? "").trim().toLowerCase();
  const clsFilter = opts.classification || null;
  const limit = opts.limit ?? 20;
  const provider = opts.provider ?? "OpenFreeMap Global 3D";
  const scored: { score: number; item: BuildingSearchResult }[] = [];

  for (const b of buildings) {
    const tags = b.tags ?? {};
    const effProvider = b.source || provider;
    const resolved = resolveBuildingIdentifiers({
      buildingId: b.id,
      osmId: b.osm_id,
      rawTags: tags,
      provider: effProvider,
    });
    const cls = classifyBuildingWithEvidence(tags, effProvider).classification;
    if (clsFilter && cls !== clsFilter) continue;

    let score = 100;
    let reason = "";
    if (q) {
      const nameL = (b.name ?? "").toLowerCase();
      const idCandidates = [
        resolved.buildingId.toLowerCase(),
        b.id.toLowerCase(),
        String(b.osm_id),
        ...resolved.identifiers.map((i) => i.value.toLowerCase()),
      ];
      if (nameL && nameL === q) {
        score = 0;
        reason = "Exact name match";
      } else if (nameL && nameL.startsWith(q)) {
        score = 1;
        reason = "Name prefix match";
      } else if (nameL && nameL.includes(q)) {
        score = 2;
        reason = "Name match";
      } else if (idCandidates.some((cid) => cid.includes(q))) {
        score = 3;
        reason = "Building ID match";
      } else if (cls.toLowerCase().includes(q)) {
        score = 4;
        reason = `Classification (${cls})`;
      } else {
        continue;
      }
    } else {
      score = b.name ? 0 : 1;
      reason = clsFilter ? `Classification (${cls})` : "Loaded building";
    }

    const heightStatus: ConfidenceStatus =
      b.height_source === "osm_height"
        ? "VERIFIED"
        : b.height_m > 0
          ? "ESTIMATED"
          : "UNAVAILABLE";

    scored.push({
      score,
      item: {
        building_id: resolved.buildingId,
        raw_id: b.id,
        id_is_stable: resolved.isStable,
        id_scheme: resolved.scheme,
        name: b.name,
        classification: cls,
        coordinates: b.center,
        height_m: b.height_m > 0 ? b.height_m : null,
        height_status: heightStatus,
        match_reason: reason,
        provider: b.source,
      },
    });
  }

  scored.sort(
    (a, b) =>
      a.score - b.score ||
      (b.item.height_m ?? 0) - (a.item.height_m ?? 0) ||
      (a.item.name ?? a.item.building_id).localeCompare(b.item.name ?? b.item.building_id),
  );
  return {
    results: scored.slice(0, limit).map((s) => s.item),
    total: scored.length,
  };
}
