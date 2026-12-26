import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { FireWorkspace } from "@/components/disaster/FireWorkspace";
import { FireLayerController } from "@/geography/fireLayer";
import type { UseFireScreeningResult } from "@/hooks/useFireScreening";

function makeFireMock(overrides?: Partial<UseFireScreeningResult>): UseFireScreeningResult {
  return {
    state: {
      scenario_id: "dis-fire-1",
      mode: "URBAN_FIRE",
      model_status: "PAUSED",
      model_version: "fire-heat-screening-0.3.0",
      sim_time_s: 120,
      max_duration_s: 1200,
      time_step_s: 60,
      step_count: 2,
      progress_pct: 10,
      ignition_points: [{ lat: 18.521, lon: 73.851, label: "Primary ignition" }],
      active_burning_cells: 4,
      burned_cells: 1,
      unburned_eligible_cells: 40,
      unburnable_cells: 10,
      nodata_cells: 5,
      fire_front_cells: 3,
      affected_area_km2: 0.021,
      burned_area_km2: 0.004,
      spread_direction_deg: 90,
      fuel_exhausted: false,
      wind: {
        wind_speed_kmh: 14,
        wind_from_deg: 270,
        wind_to_deg: 90,
        ambient_temp_c: 31,
        relative_humidity_pct: 40,
        source_type: "user_defined",
        source_label: "USER_DEFINED",
        is_forecast: false,
        timestamp: null,
        provenance: "USER_DEFINED",
      },
      fuel_moisture_pct: 35,
      fuel_moisture_provenance: "USER_DEFINED",
      heat_peak_index: 84.5,
      heat_exposed_cells: 18,
      provenance: "SIMULATED",
      disclaimer:
        "Scenario-based fire and heat screening. Not a validated fire-spread forecast or structural safety assessment.",
      updated_at: "2026-12-23T10:00:00+00:00",
    },
    diagnostics: {
      scenario_id: "dis-fire-1",
      mode: "URBAN_FIRE",
      model_version: "fire-heat-screening-0.3.0",
      model_status: "PAUSED",
      disclaimer:
        "Scenario-based fire and heat screening. Not a validated fire-spread forecast or structural safety assessment.",
      config: {
        mode: "URBAN_FIRE",
        ignition_lat: 18.521,
        ignition_lon: 73.851,
        additional_ignitions: [],
        wind_speed_kmh: 14,
        wind_from_deg: 270,
        use_live_weather: false,
        ambient_temp_c: null,
        relative_humidity_pct: null,
        fuel_moisture_pct: 35,
        assume_urban_fuel: true,
        assume_vegetation_fuel: false,
        roads_as_barriers: true,
        default_fuel_load_factor: 0.7,
        base_spread_prob: 0.45,
        burn_duration_s: 300,
        stochastic_variation: true,
        heat_decay_m: 120,
        heat_wind_stretch: 0.35,
        heat_exposure_radius_m: 420,
        grid_resolution_m: 65,
        max_cells: 2500,
        time_step_s: 60,
        max_duration_s: 1200,
        random_seed: 42,
      },
      grid: {
        rows: 10,
        cols: 10,
        total_cells: 100,
        cell_height_m: 65,
        cell_width_m: 64,
        cell_area_m2: 4160,
        bbox_area_km2: 0.416,
        grid_footprint_km2: 0.416,
        eligible_fuel_cells: 45,
        unburnable_cells: 55,
        nodata_cells: 5,
        unknown_fuel_cells: 0,
        vegetation_cells: 10,
        urban_assumed_cells: 35,
        water_barrier_cells: 8,
        road_barrier_cells: 4,
        fuel_counts: { urban_assumed: 35 },
        dem_attached: false,
        dem_valid_cells: 0,
        dem_source_resolution_m: null,
        provenance_summary: { USER_DEFINED: 35 },
      },
      wind: null,
      computation_ms: 4.2,
      missing_inputs: ["Verified building construction material dataset unavailable."],
      assumptions: ["Mode: URBAN_FIRE"],
      limitations: ["Not a validated fire forecast."],
      warnings: [],
      events: [],
      provenance_summary: { building_materials: "UNAVAILABLE" },
      updated_at: "2026-12-23T10:00:00+00:00",
    },
    spread: {
      scenario_id: "dis-fire-1",
      mode: "URBAN_FIRE",
      model_status: "PAUSED",
      truncated: false,
      total_reported_cells: 1,
      returned_cells: 1,
      cells: [],
      front_cells: [],
      series: [
        { step: 1, sim_time_s: 60, burning_cells: 2, burned_cells: 0, new_burning_cells: 1, affected_area_km2: 0.008, burned_area_km2: 0, spread_direction_deg: 90 },
        { step: 2, sim_time_s: 120, burning_cells: 4, burned_cells: 1, new_burning_cells: 2, affected_area_km2: 0.021, burned_area_km2: 0.004, spread_direction_deg: 90 },
      ],
      spread_direction_deg: 90,
      wind_to_deg: 90,
      wind_speed_kmh: 14,
      provenance: "SIMULATED",
      disclaimer: "Screening only.",
    },
    heat: {
      scenario_id: "dis-fire-1",
      mode: "URBAN_FIRE",
      unit: "relative_index_0_100",
      is_physical_temperature: false,
      is_radiative_flux_kw_m2: false,
      peak_index: 84.5,
      mean_exposed_index: 42.1,
      exposed_cells: 18,
      returned_cells: 18,
      truncated: false,
      cells: [],
      legend: [
        { category: "low", label: "Low", min_index: 15, max_index: 35, color: "#fde68a" },
        { category: "extreme", label: "Extreme", min_index: 80, max_index: 100, color: "#dc2626" },
      ],
      wind_stretch_applied: true,
      provenance: "SIMULATED",
      note: "Relative dimensionless index.",
    },
    exposure: {
      scenario_id: "dis-fire-1",
      mode: "URBAN_FIRE",
      total_buildings_checked: 20,
      exposed_buildings_count: 3,
      in_fire_zone_buildings_count: 1,
      buildings: [
        {
          building_id: "b1",
          name: "Test Hall",
          classification: "commercial",
          exposed: true,
          in_fire_zone: true,
          exposure_category: "extreme",
          relative_heat_index: 84.5,
          distance_to_fire_m: 12,
          exposure_duration_s: 120,
          note: "Centroid only",
          provenance: "SIMULATED",
        },
      ],
      total_roads_checked: 10,
      exposed_roads_count: 2,
      in_fire_zone_roads_count: 0,
      roads: [],
      exposed_vegetation_cells: 2,
      geometry_limitation: "Centroid only",
      provenance: "SIMULATED",
      disclaimer: "Screening only.",
    },
    loading: false,
    error: null,
    toggles: {
      activeFire: true,
      burnedArea: true,
      fuelEligibility: false,
      heatExposure: true,
      buildingExposure: true,
      roadExposure: true,
      windDirection: true,
    },
    setToggle: vi.fn(),
    configure: vi.fn().mockResolvedValue(undefined),
    prepare: vi.fn().mockResolvedValue(undefined),
    run: vi.fn().mockResolvedValue(undefined),
    step: vi.fn().mockResolvedValue(undefined),
    reset: vi.fn().mockResolvedValue(undefined),
    computeExposure: vi.fn().mockResolvedValue(undefined),
    clearLocal: vi.fn(),
    ...overrides,
  };
}

describe("FireWorkspace (Step 6.3)", () => {
  it("renders persistent disclaimer, overview metrics, tabs, toggles, and lifecycle actions", async () => {
    const user = userEvent.setup();
    const mock = makeFireMock();
    const onPrepare = vi.fn();
    const onExp = vi.fn();
    const onSel = vi.fn();
    render(
      <FireWorkspace
        fire={mock}
        onPrepareGrid={onPrepare}
        onComputeExposure={onExp}
        onSelectBuildingId={onSel}
      />,
    );

    expect(
      screen.getByText(/Scenario-based fire and heat screening\. Not a validated fire-spread forecast/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/84\.5 \/ 100/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Prepare Fuel/i }));
    expect(onPrepare).toHaveBeenCalledWith(false);

    await user.click(screen.getByRole("button", { name: "Step fire screening" }));
    expect(mock.step).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Reset fire screening" }));
    expect(mock.reset).toHaveBeenCalledTimes(1);

    // Map layer toggles
    await user.click(screen.getByRole("button", { name: "Map" }));
    await user.click(screen.getByLabelText("Relative Heat Exposure (0–100)"));
    expect(mock.setToggle).toHaveBeenCalledWith("heatExposure", false);

    // Heat tab clearly distinguishes dimensionless index
    await user.click(screen.getByRole("button", { name: "Heat" }));
    expect(screen.getByText(/NOT air\/flame temperature/i)).toBeInTheDocument();

    // Configuration apply
    await user.click(screen.getByRole("button", { name: "Cfg" }));
    await user.selectOptions(screen.getByLabelText("Fire scenario mode"), "VEGETATION_FIRE");
    await user.click(screen.getByRole("button", { name: "Apply Fire Config" }));
    expect(mock.configure).toHaveBeenCalledWith(expect.objectContaining({ mode: "VEGETATION_FIRE" }));

    // Buildings & Roads tabs
    await user.click(screen.getByRole("button", { name: "Bldg" }));
    await user.click(screen.getByRole("button", { name: /Test Hall/i }));
    expect(onSel).toHaveBeenCalledWith("b1");

    await user.click(screen.getByRole("button", { name: "Road" }));
    expect(screen.getByText(/Road-midpoint screening only/i)).toBeInTheDocument();

    // Diagnostics tab
    await user.click(screen.getByRole("button", { name: "Diag" }));
    expect(screen.getByText(/Verified building construction material dataset unavailable/i)).toBeInTheDocument();
  });

  it("displays explicit error alert when API call fails", () => {
    const mock = makeFireMock({ error: "No eligible fuel cells available" });
    render(<FireWorkspace fire={mock} onPrepareGrid={vi.fn()} onComputeExposure={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveTextContent("No eligible fuel cells available");
  });
});

describe("FireLayerController cleanup", () => {
  it("disposes cleanly even when Cesium viewer is already destroyed", () => {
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

    const ctrl = new FireLayerController(fakeCesium, fakeViewer);
    ctrl.dispose();
    expect(polyColl.destroy).toHaveBeenCalledTimes(1);
    expect(ptColl.destroy).toHaveBeenCalledTimes(1);
  });
});
