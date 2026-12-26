import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { EarthquakeWorkspace } from "@/components/disaster/EarthquakeWorkspace";
import { EarthquakeLayerController } from "@/geography/earthquakeLayer";
import type { UseEarthquakeScreeningResult } from "@/hooks/useEarthquakeScreening";

function makeEqMock(overrides?: Partial<UseEarthquakeScreeningResult>): UseEarthquakeScreeningResult {
  return {
    state: {
      scenario_id: "dis-eq-1",
      model_status: "PAUSED",
      model_version: "eq-shaking-screening-0.4.0",
      epicentre_lat: 18.5214,
      epicentre_lon: 73.8545,
      magnitude_mw: 5.8,
      focal_depth_km: 12,
      analysis_radius_km: 5,
      attenuation_profile: "standard",
      attenuation_exponent: 1.5,
      site_amplification_factor: 1,
      reference_pga_g: null,
      sim_time_s: 10,
      max_duration_s: 60,
      time_step_s: 5,
      step_count: 2,
      progress_pct: 16.7,
      wave_sweep_radius_km: 3.5,
      peak_shaking_index: 56,
      exposed_cells: 42,
      exposed_buildings_count: 8,
      total_buildings_checked: 10,
      unknown_vulnerability_count: 9,
      exposed_infrastructure_count: 3,
      total_infrastructure_checked: 3,
      geological_data_status: "DATA UNAVAILABLE",
      provenance: "ESTIMATED",
      disclaimer:
        "Earthquake scenario screening based on configured assumptions and available geographic data. Not a validated seismic hazard forecast or structural safety assessment.",
      updated_at: "2026-12-23T12:00:00+00:00",
    },
    shaking: {
      scenario_id: "dis-eq-1",
      unit: "relative_index_0_100",
      is_validated_gmpe: false,
      is_physical_mmi: false,
      is_observed_pga: false,
      reference_pga_user_defined: false,
      epicentre_lat: 18.5214,
      epicentre_lon: 73.8545,
      wave_sweep_radius_km: 3.5,
      peak_index: 56,
      exposed_cells: 42,
      returned_cells: 42,
      truncated: false,
      cells: [],
      rings: [],
      legend: [{ category: "moderate", label: "Moderate", min_index: 35, max_index: 60, color: "#fdba74" }],
      provenance: "ESTIMATED",
      note: "Relative screening index.",
    },
    buildings: {
      scenario_id: "dis-eq-1",
      total_checked: 10,
      exposed_count: 8,
      unknown_or_insufficient_count: 9,
      by_category: { moderate: 8 },
      by_vulnerability: { INSUFFICIENT_DATA: 9 },
      returned_count: 1,
      items: [
        {
          building_id: "b1",
          name: "Synthetic Hall",
          category: "civic",
          epicentral_distance_km: 0.4,
          shaking_index: 55.2,
          shaking_category: "moderate",
          assumed_pga_g: null,
          vulnerability_indicator: "INSUFFICIENT_DATA",
          material_tag: null,
          material_provenance: "UNAVAILABLE",
          construction_year: null,
          year_provenance: "UNAVAILABLE",
          height_m: 12,
          height_provenance: "ESTIMATED",
          levels: null,
          levels_provenance: "UNAVAILABLE",
          data_completeness: "insufficient",
          note: "Indicator only.",
        },
      ],
      limitation: "Missing structural attributes yield INSUFFICIENT_DATA.",
      disclaimer: "Screening only.",
    },
    infrastructure: {
      scenario_id: "dis-eq-1",
      total_checked: 3,
      exposed_count: 3,
      by_layer: { roads: 2, bridges: 1 },
      by_category: { moderate: 3 },
      returned_count: 0,
      items: [],
      limitation: "Does not indicate bridge failure or road closure.",
      disclaimer: "Screening only.",
    },
    diagnostics: {
      scenario_id: "dis-eq-1",
      model_version: "eq-shaking-screening-0.4.0",
      model_status: "PAUSED",
      config: {
        epicentre_lat: null,
        epicentre_lon: null,
        magnitude_mw: 5.8,
        focal_depth_km: 12,
        analysis_radius_km: 5,
        attenuation_profile: "standard",
        attenuation_slope: 1.5,
        site_amplification_factor: 1,
        reference_pga_g: null,
        wave_sweep_km_per_s: 0.35,
        grid_resolution_m: 200,
        max_cells: 1600,
        time_step_s: 5,
        max_duration_s: 60,
        random_seed: 42,
      },
      grid: {
        rows: 20,
        cols: 20,
        total_cells: 400,
        cells_within_radius: 312,
        cell_height_m: 200,
        cell_width_m: 198,
        cell_area_m2: 39600,
        grid_footprint_km2: 15.84,
        analysis_radius_km: 5,
        attenuation_exponent: 1.5,
        attenuation_profile: "standard",
      },
      computation_ms: 3.1,
      geological_data_status: "DATA UNAVAILABLE",
      missing_inputs: ["Geological soil site-class / Vs30 dataset (DATA UNAVAILABLE)."],
      assumptions: ["Relative screening heuristic."],
      limitations: ["Not a validated GMPE."],
      warnings: [],
      events: [],
      disclaimer: "Screening only.",
      updated_at: "2026-12-23T12:00:00+00:00",
    },
    provenance: {
      scenario_id: "dis-eq-1",
      model_version: "eq-shaking-screening-0.4.0",
      is_validated_gmpe: false,
      entries: [
        { field: "Geological / soil / Vs30", source: "None configured", provenance: "UNAVAILABLE", note: "DATA UNAVAILABLE." },
      ],
      disclaimer: "Screening only.",
    },
    loading: false,
    error: null,
    toggles: { epicentre: true, rings: true, heatmap: true, buildings: true, infrastructure: true, sweepWave: true },
    setToggle: vi.fn(),
    configure: vi.fn().mockResolvedValue(undefined),
    prepare: vi.fn().mockResolvedValue(undefined),
    run: vi.fn().mockResolvedValue(undefined),
    step: vi.fn().mockResolvedValue(undefined),
    reset: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe("EarthquakeWorkspace (Step 6.4)", () => {
  it("renders disclaimer, geological DATA UNAVAILABLE, tabs, toggles, and config", async () => {
    const user = userEvent.setup();
    const mock = makeEqMock();
    const onPrepare = vi.fn();
    const onSel = vi.fn();
    render(<EarthquakeWorkspace earthquake={mock} onPrepareGrid={onPrepare} onSelectBuildingId={onSel} />);

    expect(
      screen.getByText(/Earthquake scenario screening based on configured assumptions/i),
    ).toBeInTheDocument();
    expect(screen.getByText("DATA UNAVAILABLE")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Prepare Grid/i }));
    expect(onPrepare).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Step earthquake screening" }));
    expect(mock.step).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Shake" }));
    expect(screen.getByText(/NOT a validated GMPE/i)).toBeInTheDocument();
    await user.click(screen.getByLabelText("Concentric Distance Rings"));
    expect(mock.setToggle).toHaveBeenCalledWith("rings", false);

    await user.click(screen.getByRole("button", { name: "Bldg" }));
    expect(screen.getByText("INSUFFICIENT_DATA")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Synthetic Hall/i }));
    expect(onSel).toHaveBeenCalledWith("b1");

    await user.click(screen.getByRole("button", { name: "Infra" }));
    expect(screen.getByText(/Does not indicate bridge failure/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Prov" }));
    expect(screen.getByText(/Geological \/ soil \/ Vs30/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cfg" }));
    await user.selectOptions(screen.getByLabelText("Earthquake attenuation profile"), "rapid");
    await user.click(screen.getByRole("button", { name: "Apply Earthquake Config" }));
    expect(mock.configure).toHaveBeenCalledWith(expect.objectContaining({ attenuation_profile: "rapid" }));
  });
});

describe("EarthquakeLayerController cleanup", () => {
  it("disposes safely even when Cesium viewer is already destroyed", () => {
    const polyColl = { removeAll: vi.fn(), add: vi.fn(), isDestroyed: () => false, destroy: vi.fn() };
    const ptColl = { removeAll: vi.fn(), add: vi.fn(), isDestroyed: () => false, destroy: vi.fn() };
    const fakeCesium = {
      PolylineCollection: vi.fn(() => polyColl),
      PointPrimitiveCollection: vi.fn(() => ptColl),
    } as unknown as import("@/geography/layerBuilder").CesiumModule;
    const fakeViewer = {
      isDestroyed: () => true,
      scene: { primitives: { add: vi.fn(), remove: vi.fn() } },
    } as unknown as import("cesium").Viewer;

    const ctrl = new EarthquakeLayerController(fakeCesium, fakeViewer);
    ctrl.dispose();
    expect(polyColl.destroy).toHaveBeenCalledTimes(1);
    expect(ptColl.destroy).toHaveBeenCalledTimes(1);
  });
});
