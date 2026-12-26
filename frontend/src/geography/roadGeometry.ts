import type { RoadDetailLevel } from "@/geography/renderingSettings";
import type { VectorFeature } from "@/types/geography";

export interface RoadWidthResult {
  widthM: number;
  source: "osm_width" | "lanes_estimated" | "class_estimated";
}

/**
 * Resolve real-world road surface width (meters) from OSM attributes,
 * falling back cleanly to documented class-based engineering estimates.
 */
export function resolveRoadWidthM(road: VectorFeature): RoadWidthResult {
  const tags = road.tags ?? {};
  const rawWidth = tags["width"];
  if (rawWidth !== undefined && rawWidth !== null) {
    const parsed = parseFloat(String(rawWidth).replace(/[^0-9.]/g, ""));
    if (Number.isFinite(parsed) && parsed >= 1.5 && parsed <= 42) {
      return { widthM: parsed, source: "osm_width" };
    }
  }
  const lanes = road.lanes ?? null;
  if (typeof lanes === "number" && lanes >= 1 && lanes <= 12) {
    return {
      widthM: Math.min(40, Number((lanes * 3.25 + 1.4).toFixed(1))),
      source: "lanes_estimated",
    };
  }
  const isRamp = String(tags["ramp"] ?? "").toLowerCase() === "yes";
  const cls = String(road.category ?? road.feature_class ?? "").toLowerCase();
  let widthM = 4.8;
  switch (cls) {
    case "motorway":
    case "motorway_link":
      widthM = 16.0;
      break;
    case "trunk":
    case "trunk_link":
      widthM = 13.0;
      break;
    case "primary":
    case "primary_link":
      widthM = 10.5;
      break;
    case "secondary":
    case "secondary_link":
      widthM = 8.5;
      break;
    case "tertiary":
    case "tertiary_link":
      widthM = 7.0;
      break;
    case "residential":
    case "minor":
    case "unclassified":
    case "living_street":
      widthM = 5.6;
      break;
    case "service":
    case "track":
      widthM = 3.8;
      break;
    case "pedestrian":
    case "footway":
    case "path":
    case "cycleway":
    case "steps":
      widthM = 2.2;
      break;
  }
  if (isRamp && widthM > 6.5) {
    widthM = Number(Math.max(5.2, widthM * 0.62).toFixed(1));
  }
  return { widthM, source: "class_estimated" };
}

export function resolveRoadAsphaltHex(category: string | null | undefined): string {
  const cls = String(category ?? "").toLowerCase();
  switch (cls) {
    case "motorway":
    case "motorway_link":
    case "trunk":
    case "trunk_link":
      return "#2f343a";
    case "primary":
    case "primary_link":
      return "#383e45";
    case "secondary":
    case "secondary_link":
      return "#424850";
    case "tertiary":
    case "tertiary_link":
      return "#4d535c";
    case "residential":
    case "minor":
    case "unclassified":
    case "living_street":
      return "#575e66";
    case "service":
    case "track":
      return "#666d75";
    case "pedestrian":
    case "footway":
    case "path":
    case "cycleway":
    case "steps":
      return "#9b958a";
    default:
      return "#545b63";
  }
}

export function shouldHaveMarkings(cls: string, widthM: number): boolean {
  if (widthM < 6.5) return false;
  return (
    cls === "motorway" ||
    cls === "trunk" ||
    cls === "primary" ||
    cls === "secondary" ||
    cls === "tertiary"
  );
}

export function shouldHaveSidewalk(cls: string, detail: RoadDetailLevel): boolean {
  if (detail === "minimal") return false;
  if (detail === "high") {
    return (
      cls === "primary" ||
      cls === "secondary" ||
      cls === "tertiary" ||
      cls === "residential" ||
      cls === "minor" ||
      cls === "unclassified" ||
      cls === "living_street"
    );
  }
  return cls === "primary" || cls === "secondary" || cls === "tertiary";
}

function unitPerDeg(lat: number): { mPerLon: number; mPerLat: number } {
  return {
    mPerLon: 111_320 * Math.max(0.08, Math.abs(Math.cos((lat * Math.PI) / 180))),
    mPerLat: 110_540,
  };
}

/**
 * Convert a polyline centerline into a clean buffered polygon ring (lon/lat degrees)
 * with clamped miter bends and semicircular end caps for seamless junction overlaps.
 */
export function buildRibbonPolygonRing(
  line: [number, number][],
  widthM: number,
  options?: { capSegments?: number },
): [number, number][] | null {
  if (line.length < 2 || widthM <= 0.1) return null;
  const half = widthM * 0.5;
  const refLon = line[0][0];
  const refLat = line[0][1];
  const { mPerLon, mPerLat } = unitPerDeg(refLat);

  // Deduplicate near-identical consecutive points in metric space.
  const pts: [number, number][] = [];
  for (const [lon, lat] of line) {
    const x = (lon - refLon) * mPerLon;
    const y = (lat - refLat) * mPerLat;
    const prev = pts[pts.length - 1];
    if (prev && Math.hypot(x - prev[0], y - prev[1]) < 0.25) continue;
    pts.push([x, y]);
  }
  if (pts.length < 2) return null;

  const segNormals: [number, number][] = [];
  const segDirs: [number, number][] = [];
  for (let i = 0; i < pts.length - 1; i++) {
    const dx = pts[i + 1][0] - pts[i][0];
    const dy = pts[i + 1][1] - pts[i][1];
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    segDirs.push([ux, uy]);
    segNormals.push([-uy, ux]);
  }

  const left: [number, number][] = [];
  const right: [number, number][] = [];

  for (let i = 0; i < pts.length; i++) {
    let nx: number;
    let ny: number;
    let scale = 1.0;
    if (i === 0) {
      [nx, ny] = segNormals[0];
    } else if (i === pts.length - 1) {
      [nx, ny] = segNormals[segNormals.length - 1];
    } else {
      const n0 = segNormals[i - 1];
      const n1 = segNormals[i];
      let mx = n0[0] + n1[0];
      let my = n0[1] + n1[1];
      const mlen = Math.hypot(mx, my);
      if (mlen < 0.05) {
        [nx, ny] = n1;
      } else {
        mx /= mlen;
        my /= mlen;
        const dot = mx * n1[0] + my * n1[1];
        scale = Math.min(2.0, 1.0 / Math.max(0.45, Math.abs(dot)));
        nx = mx;
        ny = my;
      }
    }
    const off = half * scale;
    left.push([pts[i][0] + nx * off, pts[i][1] + ny * off]);
    right.push([pts[i][0] - nx * off, pts[i][1] - ny * off]);
  }

  const capSegs = options?.capSegments ?? 3;
  const ringXY: [number, number][] = [];

  // Start semicircular cap (from right[0] around back to left[0]).
  const sd0 = segDirs[0];
  const sn0 = segNormals[0];
  for (let s = 1; s < capSegs; s++) {
    const a = -Math.PI / 2 - (Math.PI * s) / capSegs;
    const cx = pts[0][0] + (sd0[0] * Math.cos(a) + sn0[0] * Math.sin(a)) * half;
    const cy = pts[0][1] + (sd0[1] * Math.cos(a) + sn0[1] * Math.sin(a)) * half;
    ringXY.push([cx, cy]);
  }
  for (const p of left) ringXY.push(p);

  // End semicircular cap (from left[last] around front to right[last]).
  const last = pts.length - 1;
  const sdl = segDirs[segDirs.length - 1];
  const snl = segNormals[segNormals.length - 1];
  for (let s = 1; s < capSegs; s++) {
    const a = Math.PI / 2 - (Math.PI * s) / capSegs;
    const cx = pts[last][0] + (sdl[0] * Math.cos(a) + snl[0] * Math.sin(a)) * half;
    const cy = pts[last][1] + (sdl[1] * Math.cos(a) + snl[1] * Math.sin(a)) * half;
    ringXY.push([cx, cy]);
  }
  for (let i = right.length - 1; i >= 0; i--) ringXY.push(right[i]);

  if (ringXY.length < 4) return null;
  return ringXY.map(([x, y]) => [refLon + x / mPerLon, refLat + y / mPerLat]);
}

/**
 * Build thin offset lane marking strips (dashed centerlines + optional edge lines)
 * in metric space without excessive geometry overhead.
 */
export function buildDashedCenterlineRibbons(
  line: [number, number][],
  dashM = 5.5,
  gapM = 6.5,
  strokeWidthM = 0.24,
  maxDashes = 16,
): [number, number][][] {
  if (line.length < 2) return [];
  const refLon = line[0][0];
  const refLat = line[0][1];
  const { mPerLon, mPerLat } = unitPerDeg(refLat);
  const out: [number, number][][] = [];
  const cycle = dashM + gapM;

  for (let i = 0; i < line.length - 1 && out.length < maxDashes; i++) {
    const x0 = (line[i][0] - refLon) * mPerLon;
    const y0 = (line[i][1] - refLat) * mPerLat;
    const x1 = (line[i + 1][0] - refLon) * mPerLon;
    const y1 = (line[i + 1][1] - refLat) * mPerLat;
    const dx = x1 - x0;
    const dy = y1 - y0;
    const len = Math.hypot(dx, dy);
    if (len < 6.0) continue;
    const ux = dx / len;
    const uy = dy / len;
    const nx = (-uy * strokeWidthM) * 0.5;
    const ny = (ux * strokeWidthM) * 0.5;

    for (let s = 2.0; s + 2.5 < len && out.length < maxDashes; s += cycle) {
      const e = Math.min(len - 1.5, s + dashM);
      if (e - s < 1.8) break;
      const sx = x0 + ux * s;
      const sy = y0 + uy * s;
      const ex = x0 + ux * e;
      const ey = y0 + uy * e;
      out.push([
        [refLon + (sx + nx) / mPerLon, refLat + (sy + ny) / mPerLat],
        [refLon + (ex + nx) / mPerLon, refLat + (ey + ny) / mPerLat],
        [refLon + (ex - nx) / mPerLon, refLat + (ey - ny) / mPerLat],
        [refLon + (sx - nx) / mPerLon, refLat + (sy - ny) / mPerLat],
      ]);
    }
  }
  return out;
}

/**
 * Build left and right parapet curb ribbons for an elevated bridge deck.
 */
export function buildBridgeParapetRibbons(
  line: [number, number][],
  deckWidthM: number,
  curbWidthM = 0.55,
): [number, number][][] {
  if (line.length < 2) return [];
  const refLat = line[0][1];
  const { mPerLon, mPerLat } = unitPerDeg(refLat);
  const offset = deckWidthM * 0.5 - curbWidthM * 0.4;
  const leftLine: [number, number][] = [];
  const rightLine: [number, number][] = [];

  for (let i = 0; i < line.length; i++) {
    const a = line[Math.max(0, i - 1)];
    const b = line[Math.min(line.length - 1, i + 1)];
    const dx = (b[0] - a[0]) * mPerLon;
    const dy = (b[1] - a[1]) * mPerLat;
    const len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len;
    const ny = dx / len;
    leftLine.push([line[i][0] + (nx * offset) / mPerLon, line[i][1] + (ny * offset) / mPerLat]);
    rightLine.push([line[i][0] - (nx * offset) / mPerLon, line[i][1] - (ny * offset) / mPerLat]);
  }

  const out: [number, number][][] = [];
  const lr = buildRibbonPolygonRing(leftLine, curbWidthM, { capSegments: 2 });
  const rr = buildRibbonPolygonRing(rightLine, curbWidthM, { capSegments: 2 });
  if (lr) out.push(lr);
  if (rr) out.push(rr);
  return out;
}

export interface RoadJunctionNode {
  lon: number;
  lat: number;
  degree: number;
  maxWidthM: number;
  asphaltHex: string;
}

/**
 * Detect genuine road junctions (nodes where 3+ segments meet) within ~3.5 m tolerance
 * using spatial cell quantization so overlapping ribbons merge into seamless intersections.
 */
export function detectRoadJunctions(
  roads: { line: [number, number][]; widthM: number; cls: string; asphaltHex: string }[],
  maxJunctions = 220,
): RoadJunctionNode[] {
  const buckets = new Map<
    string,
    { sumLon: number; sumLat: number; count: number; maxW: number; hex: string }
  >();
  // ~0.000035 deg ≈ 3.8 m latitude grid
  const quant = (v: number) => Math.round(v / 0.000035);

  for (const r of roads) {
    if (r.line.length < 2) continue;
    if (
      r.cls === "footway" ||
      r.cls === "path" ||
      r.cls === "steps" ||
      r.cls === "cycleway"
    ) {
      continue;
    }
    const ends = [r.line[0], r.line[r.line.length - 1]];
    for (const [lon, lat] of ends) {
      const key = `${quant(lat)}:${quant(lon)}`;
      const entry = buckets.get(key);
      if (entry) {
        entry.sumLon += lon;
        entry.sumLat += lat;
        entry.count += 1;
        if (r.widthM > entry.maxW) {
          entry.maxW = r.widthM;
          entry.hex = r.asphaltHex;
        }
      } else {
        buckets.set(key, { sumLon: lon, sumLat: lat, count: 1, maxW: r.widthM, hex: r.asphaltHex });
      }
    }
  }

  const out: RoadJunctionNode[] = [];
  for (const b of buckets.values()) {
    if (b.count < 3) continue;
    out.push({
      lon: b.sumLon / b.count,
      lat: b.sumLat / b.count,
      degree: b.count,
      maxWidthM: b.maxW,
      asphaltHex: b.hex,
    });
  }
  out.sort((a, b) => b.maxWidthM - a.maxWidthM || b.degree - a.degree);
  return out.slice(0, maxJunctions);
}

/** Smooth circular asphalt junction apron polygon for seamless intersection merges. */
export function buildJunctionDiscRing(
  lon: number,
  lat: number,
  radiusM: number,
  segments = 12,
): [number, number][] {
  const { mPerLon, mPerLat } = unitPerDeg(lat);
  const ring: [number, number][] = [];
  for (let i = 0; i < segments; i++) {
    const a = (i / segments) * Math.PI * 2;
    ring.push([lon + (Math.cos(a) * radiusM) / mPerLon, lat + (Math.sin(a) * radiusM) / mPerLat]);
  }
  return ring;
}

/**
 * Build subtle parallel double-centerline ribbons for wide two-way arterial roads
 * (motorway, trunk, primary) without guessing lanes on narrow streets.
 */
export function buildDoubleCenterlineRibbons(
  line: [number, number][],
  offsetEachM = 0.22,
  strokeWidthM = 0.16,
): [number, number][][] {
  if (line.length < 2) return [];
  const { mPerLon, mPerLat } = unitPerDeg(line[0][1]);
  const leftLine: [number, number][] = [];
  const rightLine: [number, number][] = [];
  for (let i = 0; i < line.length; i++) {
    const a = line[Math.max(0, i - 1)];
    const b = line[Math.min(line.length - 1, i + 1)];
    const dx = (b[0] - a[0]) * mPerLon;
    const dy = (b[1] - a[1]) * mPerLat;
    const len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len;
    const ny = dx / len;
    leftLine.push([line[i][0] + (nx * offsetEachM) / mPerLon, line[i][1] + (ny * offsetEachM) / mPerLat]);
    rightLine.push([line[i][0] - (nx * offsetEachM) / mPerLon, line[i][1] - (ny * offsetEachM) / mPerLat]);
  }
  const out: [number, number][][] = [];
  const l = buildRibbonPolygonRing(leftLine, strokeWidthM, { capSegments: 1 });
  const r = buildRibbonPolygonRing(rightLine, strokeWidthM, { capSegments: 1 });
  if (l) out.push(l);
  if (r) out.push(r);
  return out;
}

/** Solid outer edge lines along wide roads for crisp curb separation. */
export function buildEdgeLineRibbons(
  line: [number, number][],
  roadWidthM: number,
  insetM = 0.45,
  strokeWidthM = 0.16,
): [number, number][][] {
  if (line.length < 2 || roadWidthM < 7.0) return [];
  const off = Math.max(2.0, roadWidthM * 0.5 - insetM);
  return buildDoubleCenterlineRibbons(line, off, strokeWidthM);
}

/**
 * Build subtle zebra crosswalk stripes across the end of an approaching arterial road
 * strictly at verified 3+/4-way junction nodes.
 */
export function buildCrosswalkStripes(
  startPt: [number, number],
  towardPt: [number, number],
  roadWidthM: number,
  setbackM = 6.0,
): [number, number][][] {
  const { mPerLon, mPerLat } = unitPerDeg(startPt[1]);
  const dx = (towardPt[0] - startPt[0]) * mPerLon;
  const dy = (towardPt[1] - startPt[1]) * mPerLat;
  const len = Math.hypot(dx, dy);
  if (len < setbackM + 4.0) return [];
  const ux = dx / len;
  const uy = dy / len;
  const nx = -uy;
  const ny = ux;
  const cx = ux * setbackM;
  const cy = uy * setbackM;
  const halfW = Math.max(2.0, roadWidthM * 0.5 - 0.8);
  const stripeLen = 2.6;
  const stripeW = 0.42;
  const spacing = 1.05;
  const out: [number, number][][] = [];
  for (let latOff = -halfW; latOff <= halfW; latOff += spacing) {
    const px = cx + nx * latOff;
    const py = cy + ny * latOff;
    out.push([
      [startPt[0] + (px - ux * stripeLen * 0.5 - nx * stripeW * 0.5) / mPerLon, startPt[1] + (py - uy * stripeLen * 0.5 - ny * stripeW * 0.5) / mPerLat],
      [startPt[0] + (px + ux * stripeLen * 0.5 - nx * stripeW * 0.5) / mPerLon, startPt[1] + (py + uy * stripeLen * 0.5 - ny * stripeW * 0.5) / mPerLat],
      [startPt[0] + (px + ux * stripeLen * 0.5 + nx * stripeW * 0.5) / mPerLon, startPt[1] + (py + uy * stripeLen * 0.5 + ny * stripeW * 0.5) / mPerLat],
      [startPt[0] + (px - ux * stripeLen * 0.5 + nx * stripeW * 0.5) / mPerLon, startPt[1] + (py - uy * stripeLen * 0.5 + ny * stripeW * 0.5) / mPerLat],
    ]);
  }
  return out;
}

/**
 * Sample points along a bridge line strictly INSIDE mapped water polygons
 * so piers are placed only over real water crossings (never on dry ground/buildings).
 */
export function findBridgeWaterPiers(
  bridgeLine: [number, number][],
  waterPolygons: [number, number][][],
  spacingM = 34.0,
  maxPiers = 8,
): [number, number][] {
  if (bridgeLine.length < 2 || waterPolygons.length === 0) return [];
  const inRing = (lon: number, lat: number, ring: [number, number][]) => {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i];
      const [xj, yj] = ring[j];
      const hit = yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi || 1e-12) + xi;
      if (hit) inside = !inside;
    }
    return inside;
  };
  const { mPerLon, mPerLat } = unitPerDeg(bridgeLine[0][1]);
  const out: [number, number][] = [];
  for (let i = 0; i < bridgeLine.length - 1 && out.length < maxPiers; i++) {
    const a = bridgeLine[i];
    const b = bridgeLine[i + 1];
    const segLen = Math.hypot((b[0] - a[0]) * mPerLon, (b[1] - a[1]) * mPerLat);
    if (segLen < 18.0) continue;
    for (let d = spacingM * 0.6; d < segLen - 10.0 && out.length < maxPiers; d += spacingM) {
      const t = d / segLen;
      const lon = a[0] + (b[0] - a[0]) * t;
      const lat = a[1] + (b[1] - a[1]) * t;
      if (waterPolygons.some((poly) => inRing(lon, lat, poly))) {
        out.push([lon, lat]);
      }
    }
  }
  return out;
}
