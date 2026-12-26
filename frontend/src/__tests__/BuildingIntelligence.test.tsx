import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BuildingSearch } from "@/components/geography/BuildingSearch";
import { FeatureInspector } from "@/components/geography/FeatureInspector";
import {
  buildBuildingIntelligence,
  calculatePolygonAreaM2,
  classifyBuildingWithEvidence,
  searchLoadedBuildings,
} from "@/geography/buildingIntelligence";
import type { BuildingFeature } from "@/types/geography";

const SAMPLE_BUILDINGS: BuildingFeature[] = [
  {
    id: "building:101",
    osm_id: 101,
    name: "Shaniwar Wada",
    category: "civic",
    building_type: "historic",
    address: "Shaniwar Peth, Pune",
    polygon: [
      [73.855, 18.519],
      [73.856, 18.519],
      [73.856, 18.52],
      [73.855, 18.52],
      [73.855, 18.519],
    ],
    center: [73.8555, 18.5195],
    height_m: 15,
    height_source: "osm_height",
    height_quality: "real",
    levels: 3,
    levels_quality: "real",
    roof_info: {},
    source: "OpenStreetMap Overpass API",
    attribution: "© OpenStreetMap contributors",
    last_fetched_at: "2026-12-23T00:00:00Z",
    tags: { building: "public", height: "15", "building:levels": "3" },
  },
  {
    id: "building:202",
    osm_id: 202,
    name: null,
    category: "unknown",
    building_type: null,
    address: null,
    polygon: [
      [73.85, 18.52],
      [73.8501, 18.52],
      [73.8501, 18.5201],
      [73.85, 18.5201],
      [73.85, 18.52],
    ],
    center: [73.85005, 18.52005],
    height_m: 9.5,
    height_source: "default_estimated",
    height_quality: "estimated",
    levels: 3,
    levels_quality: "estimated",
    roof_info: {},
    source: "OpenFreeMap (OpenMapTiles)",
    attribution: "© OpenStreetMap contributors · OpenFreeMap",
    last_fetched_at: "2026-12-23T00:00:00Z",
    tags: { source_layer: "openfreemap_building", footprint_area_m2: 118.0 },
  },
];

describe("Step 3 Building Intelligence", () => {
  it("normalizes OSM building attributes with VERIFIED height and DERIVED footprint area", () => {
    const intel = buildBuildingIntelligence({
      provider: "OpenStreetMap Overpass API",
      attribution: "© OpenStreetMap contributors",
      buildingId: "building:101",
      osmId: 101,
      name: "Shaniwar Wada",
      coordinates: [73.8555, 18.5195],
      polygon: SAMPLE_BUILDINGS[0].polygon,
      heightM: 15,
      heightSource: "osm_height",
      levels: 3,
      levelsQuality: "real",
      rawTags: SAMPLE_BUILDINGS[0].tags,
    });
    expect(intel.building_id).toBe("osm:101");
    expect(intel.id_is_stable).toBe(true);
    expect(intel.classification).toBe("institutional");
    expect(intel.provenance.height_m.status).toBe("VERIFIED");
    expect(intel.provenance.floors.status).toBe("VERIFIED");
    expect(intel.provenance.footprint_area_m2.status).toBe("DERIVED");
    expect(calculatePolygonAreaM2(SAMPLE_BUILDINGS[0].polygon)).toBeGreaterThan(10000);
  });

  it("keeps untagged OpenFreeMap footprints unknown and Re:Earth heights ESTIMATED", () => {
    expect(
      classifyBuildingWithEvidence({ source_layer: "openfreemap_building" }, "OpenFreeMap Global 3D"),
    ).toEqual({ classification: "unknown", inferred: false, evidence: null });

    const reearth = buildBuildingIntelligence({
      provider: "Re:Earth Buildings",
      attribution: "Re:Earth / Overture",
      coordinates: [-73.98487, 40.75723],
      heightM: 152,
      heightSource: "3d_tiles_metadata",
      rawTags: {
        gers_id: "bf890fb1-0495-41f5-8808-3841b525e57e",
        height: 152,
        height_method: "explicit",
        class: "hotel",
      },
    });
    expect(reearth.building_id).toBe("overture:bf890fb1-0495-41f5-8808-3841b525e57e");
    expect(reearth.provenance.height_m.status).toBe("ESTIMATED");
    expect(reearth.provenance.floors.status).toBe("UNAVAILABLE");
    expect(reearth.provenance.footprint_area_m2.status).toBe("UNAVAILABLE");
  });

  it("renders structured Building Inspector sections and collapsible provenance", async () => {
    const user = userEvent.setup();
    const intel = buildBuildingIntelligence({
      provider: "Re:Earth Buildings",
      attribution: "Re:Earth / Overture",
      coordinates: [-73.98487, 40.75723],
      name: "Millennium Hotel Broadway Times Square",
      heightM: 152,
      heightSource: "3d_tiles_metadata",
      rawTags: {
        gers_id: "bf890fb1-0495-41f5-8808-3841b525e57e",
        height: 152,
        height_method: "explicit",
        class: "hotel",
      },
    });

    render(
      <FeatureInspector
        feature={{
          id: intel.building_id,
          layer: "buildings",
          title: intel.name!,
          subtitle: "Re:Earth Buildings",
          coordinates: { lat: 40.75723, lon: -73.98487 },
          source: intel.provider,
          attribution: intel.source_attribution,
          attributes: {},
          rawTags: intel.raw_tags,
          intelligence: intel,
        }}
        onClear={() => {}}
      />,
    );

    expect(screen.getByText("Overview")).toBeInTheDocument();
    expect(screen.getByText("Physical Details")).toBeInTheDocument();
    expect(screen.getByText("Infrastructure")).toBeInTheDocument();
    expect(screen.getByText("overture:bf890fb1-0495-41f5-8808-3841b525e57e")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Data Provenance/i }));
    expect(screen.getByText("Overture GERS ID")).toBeInTheDocument();
  });

  it("searches loaded buildings by name, ID, and classification with honest empty state", async () => {
    expect(searchLoadedBuildings(SAMPLE_BUILDINGS, { query: "shaniwar" }).results).toHaveLength(1);
    expect(searchLoadedBuildings(SAMPLE_BUILDINGS, { query: "202" }).results).toHaveLength(1);
    expect(searchLoadedBuildings(SAMPLE_BUILDINGS, { query: "nope-xyz" }).results).toHaveLength(0);

    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(
      <BuildingSearch
        buildings={SAMPLE_BUILDINGS}
        activeProviderLabel="OpenFreeMap Global 3D"
        externalTilesetActive={false}
        layerPanelOpen={true}
        onSelectBuilding={onSelect}
      />,
    );

    const input = screen.getByLabelText("Search buildings in loaded area");
    await user.type(input, "Shaniwar");
    expect(screen.getByText("Scope: loaded area (2)")).toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: /Shaniwar Wada/i }));
    expect(onSelect).toHaveBeenCalledTimes(1);

    await user.clear(input);
    await user.type(input, "zzzz-missing");
    expect(screen.getByText(/No buildings match "zzzz-missing"/i)).toBeInTheDocument();
  });
});
