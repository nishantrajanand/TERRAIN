import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { FloodWorkspace } from "@/components/disaster/FloodWorkspace";
import { FloodLayerController } from "@/geography/floodLayer";
import type { UseFloodScreeningResult } from "@/hooks/useFloodScreening";

function makeFloodMock(overrides?: Partial<UseFloodScreeningResult>): UseFloodScreeningResult {
  return {
    state: {
      scenario_id: "dis-flood-1",
      model_status: "PAUSED",
      model_version: "flood-d8-screening-0.2.0",
      disclaimer: "Terrain-based flood screening. Not a validated hydrodynamic flood forecast.",
      flood_type: "PLUVIAL",
      sim_time_s: 300,
      max_duration_s: 3600,
      time_step_s: 60,
      step_count: 5,
      progress_pct: 8.3,
      inundated_cells: 42,
      inundated_area_km2: 0.177,
      max_depth_m: 0.64,
      mean_depth_m: 0.19,
      total_volume_m3: 33600,
      terrain_coverage_pct: 100,
      missing_data_pct: 0,
      terrain_resolution_m: 65,
      rainfall: {
        intensity_mm_hr: 45,
        duration_min: 60,
        source_type: "user_defined",
        source_label: "USER_DEFINED",
        timestamp: null,
        is_forecast: false,
        provenance: "estimated",
      },
      water_level_m: null,
      water_level_datum: null,
      legend: [
        { category: "shallow", label: "Shallow", min_m: 0.05, max_m: 0.15, color: "#bae6fd" },
        { category: "deep", label: "Deep", min_m: 1.5, max_m: null, color: "#1e3a8a" },
      ],
      provenance: "simulated",
      updated_at: "2026-12-23T09:00:00+00:00",
    },
    diagnostics: {
      scenario_id: "dis-flood-1",
      model_version: "flood-d8-screening-0.2.0",
      disclaimer: "Terrain-based flood screening. Not a validated hydrodynamic flood forecast.",
      model_status: "PAUSED",
      flood_type: "PLUVIAL",
      terrain: {
        provider: "AWS Terrarium",
        tile_zoom: 12,
        native_resolution_m: 36.2,
        grid_resolution_m: 65,
        rows: 50,
        cols: 50,
        total_cells: 2500,
        valid_cells: 2500,
        missing_cells: 0,
        coverage_pct: 100,
        min_elevation_m: 540,
        max_elevation_m: 585,
        pits_filled: 3,
        tiles_requested: 1,
        tiles_loaded: 1,
        tiles_failed: 0,
        retrieved_at: "2026-12-23T09:00:00+00:00",
        vertical_datum: "Approximate MSL",
        provenance: "estimated",
        warnings: [],
      },
      rainfall: {
        intensity_mm_hr: 45,
        duration_min: 60,
        source_type: "user_defined",
        source_label: "USER_DEFINED",
        timestamp: null,
        is_forecast: false,
        provenance: "estimated",
      },
      water_level_m: null,
      water_level_source: null,
      water_level_datum: null,
      computation_ms: 42.5,
      missing_inputs: ["Storm drainage / sewer network"],
      assumptions: ["Constant infiltration"],
      limitations: ["Coarse DEM"],
      warnings: [],
    },
    extent: null,
    flow: null,
    exposure: {
      scenario_id: "dis-flood-1",
      total_buildings_checked: 10,
      exposed_buildings_count: 2,
      buildings: [
        {
          building_id: "b-1",
          name: "Low Market",
          classification: "commercial",
          exposed: true,
          exposure_category: "moderate",
          estimated_depth_m: 0.28,
          terrain_elevation_m: 542.1,
          note: "Screening estimate only.",
          provenance: "estimated",
        },
      ],
      total_roads_checked: 8,
      exposed_roads_count: 1,
      roads: [
        {
          road_id: "r-1",
          name: "River Rd",
          road_class: "primary",
          exposed: true,
          exposure_category: "low",
          estimated_depth_m: 0.12,
          terrain_elevation_m: 541.5,
          note: "Does not declare road closed.",
          provenance: "estimated",
        },
      ],
      note: "Exposure screening",
      provenance: "estimated",
    },
    loading: false,
    error: null,
    toggles: {
      extent: true,
      depthColors: true,
      flowDirections: false,
      buildingExposure: true,
      roadExposure: true,
    },
    setToggle: vi.fn(),
    configure: vi.fn().mockResolvedValue(undefined),
    prepareTerrain: vi.fn().mockResolvedValue(undefined),
    run: vi.fn().mockResolvedValue(undefined),
    step: vi.fn().mockResolvedValue(undefined),
    reset: vi.fn().mockResolvedValue(undefined),
    computeExposure: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe("FloodWorkspace (Step 6.2)", () => {
  it("renders screening disclaimer, depth legend, controls, and switches across all tabs", async () => {
    const user = userEvent.setup();
    const mock = makeFloodMock();
    render(<FloodWorkspace flood={mock} onComputeExposure={vi.fn()} />);

    expect(screen.getByText(/Not a validated hydrodynamic flood forecast/)).toBeInTheDocument();
    expect(screen.getByText(/Estimated Depth Legend/)).toBeInTheDocument();
    expect(screen.getByText("PAUSED")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Terrain" }));
    expect(mock.prepareTerrain).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Run" }));
    expect(mock.run).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Map" }));
    await user.click(screen.getByLabelText("D8 Flow Direction Arrows"));
    expect(mock.setToggle).toHaveBeenCalledWith("flowDirections", true);

    await user.click(screen.getByRole("button", { name: "Bldg" }));
    expect(screen.getByText("Low Market")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Road" }));
    expect(screen.getByText("River Rd")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Diag" }));
    expect(screen.getByText(/Storm drainage \/ sewer network/)).toBeInTheDocument();
    expect(screen.getByText(/~36\.2 m\/px/)).toBeInTheDocument();
  });
});

describe("FloodLayerController cleanup", () => {
  it("safely disposes primitives even after viewer destruction", () => {
    const lines = { removeAll: vi.fn(), add: vi.fn(), isDestroyed: () => false, destroy: vi.fn() };
    const pts = { removeAll: vi.fn(), add: vi.fn(), isDestroyed: () => false, destroy: vi.fn() };
    const fakeCesium = {
      PolylineCollection: vi.fn(() => lines),
      PointPrimitiveCollection: vi.fn(() => pts),
    } as unknown as import("@/geography/layerBuilder").CesiumModule;
    const fakeViewer = {
      isDestroyed: () => true,
      scene: { primitives: { add: vi.fn(), remove: vi.fn() } },
    } as unknown as import("cesium").Viewer;

    const ctrl = new FloodLayerController(fakeCesium, fakeViewer);
    ctrl.dispose();
    expect(lines.destroy).toHaveBeenCalledTimes(1);
    expect(pts.destroy).toHaveBeenCalledTimes(1);
  });
});
