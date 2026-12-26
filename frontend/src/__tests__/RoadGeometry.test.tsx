import { describe, expect, it } from "vitest";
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
import type { VectorFeature } from "@/types/geography";

function mkRoad(overrides?: Partial<VectorFeature>): VectorFeature {
  return {
    id: "road:1",
    osm_id: 1,
    osm_type: "way",
    layer: "roads",
    category: "primary",
    geometry_type: "LineString",
    coordinates: [
      [73.854, 18.521],
      [73.855, 18.521],
    ],
    name: "Test Rd",
    feature_class: "primary",
    surface: null,
    lanes: null,
    maxspeed: null,
    oneway: null,
    is_bridge: false,
    is_tunnel: false,
    railway_usage: null,
    electrified: null,
    quality: "real",
    source: "OpenFreeMap",
    attribution: "© OpenStreetMap contributors",
    last_fetched_at: null,
    tags: {},
    ...overrides,
  };
}

describe("Step 2.8 Physical Road Geometry", () => {
  it("prioritizes explicit width tags, then lanes, then documented class estimates", () => {
    expect(resolveRoadWidthM(mkRoad({ tags: { width: "14.5 m" } }))).toEqual({
      widthM: 14.5,
      source: "osm_width",
    });
    expect(resolveRoadWidthM(mkRoad({ lanes: 4 }))).toEqual({
      widthM: 14.4,
      source: "lanes_estimated",
    });
    expect(resolveRoadWidthM(mkRoad({ category: "motorway" }))).toEqual({
      widthM: 16.0,
      source: "class_estimated",
    });
    expect(resolveRoadWidthM(mkRoad({ category: "service" }))).toEqual({
      widthM: 3.8,
      source: "class_estimated",
    });
  });

  it("uses restrained realistic asphalt colors and gates markings/sidewalks sensibly", () => {
    expect(resolveRoadAsphaltHex("motorway")).toBe("#2f343a");
    expect(resolveRoadAsphaltHex("residential")).toBe("#575e66");
    expect(shouldHaveMarkings("primary", 10.5)).toBe(true);
    expect(shouldHaveMarkings("residential", 5.6)).toBe(false);
    expect(shouldHaveSidewalk("primary", "standard")).toBe(true);
    expect(shouldHaveSidewalk("residential", "standard")).toBe(false);
    expect(shouldHaveSidewalk("residential", "high")).toBe(true);
    expect(shouldHaveSidewalk("primary", "minimal")).toBe(false);
  });

  it("builds valid buffered road ribbons, dashed lane markings, and bridge parapets", () => {
    const line: [number, number][] = [
      [73.854, 18.521],
      [73.8545, 18.521],
      [73.855, 18.5213],
    ];
    const ring = buildRibbonPolygonRing(line, 10.0);
    expect(ring).not.toBeNull();
    expect(ring!.length).toBeGreaterThanOrEqual(8);

    const dashes = buildDashedCenterlineRibbons(line, 5.0, 6.0, 0.24, 12);
    expect(dashes.length).toBeGreaterThan(2);
    expect(dashes[0]).toHaveLength(4);

    const parapets = buildBridgeParapetRibbons(line, 10.0, 0.55);
    expect(parapets).toHaveLength(2);
    expect(buildRibbonPolygonRing([[0, 0]], 8)).toBeNull();
  });

  it("detects 3-way junctions, builds apron discs, double/edge lines, crosswalks, and water-only piers", () => {
    const jNode: [number, number] = [73.8545, 18.521];
    const junctions = detectRoadJunctions([
      { line: [[73.854, 18.521], jNode], widthM: 10.5, cls: "primary", asphaltHex: "#383e45" },
      { line: [jNode, [73.855, 18.521]], widthM: 10.5, cls: "primary", asphaltHex: "#383e45" },
      { line: [jNode, [73.8545, 18.5215]], widthM: 7.0, cls: "tertiary", asphaltHex: "#4d535c" },
    ]);
    expect(junctions).toHaveLength(1);
    expect(junctions[0].degree).toBe(3);
    expect(buildJunctionDiscRing(jNode[0], jNode[1], 5.8)).toHaveLength(12);

    expect(buildDoubleCenterlineRibbons([[73.854, 18.521], [73.855, 18.521]])).toHaveLength(2);
    expect(buildEdgeLineRibbons([[73.854, 18.521], [73.855, 18.521]], 10.5)).toHaveLength(2);
    expect(buildCrosswalkStripes(jNode, [73.855, 18.521], 10.5, 6.0).length).toBeGreaterThan(4);

    // Bridge piers placed STRICTLY inside mapped water polygons
    const waterPoly: [number, number][] = [
      [73.8542, 18.5205],
      [73.8548, 18.5205],
      [73.8548, 18.5215],
      [73.8542, 18.5215],
      [73.8542, 18.5205],
    ];
    const piersOverWater = findBridgeWaterPiers([[73.854, 18.521], [73.855, 18.521]], [waterPoly], 30.0);
    expect(piersOverWater.length).toBeGreaterThan(0);
    const piersOnDryLand = findBridgeWaterPiers([[73.86, 18.53], [73.861, 18.53]], [waterPoly], 30.0);
    expect(piersOnDryLand).toHaveLength(0);
  });

  it("reduces ramp widths proportionally compared to main carriageways", () => {
    const main = resolveRoadWidthM(mkRoad({ category: "motorway", tags: {} }));
    const ramp = resolveRoadWidthM(mkRoad({ category: "motorway", tags: { ramp: "yes" } }));
    expect(ramp.widthM).toBeLessThan(main.widthM);
  });
});
