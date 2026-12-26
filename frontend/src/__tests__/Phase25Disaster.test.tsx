import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DisasterPanel } from "@/components/disaster/DisasterPanel";
import type { UseDisasterScenariosResult } from "@/hooks/useDisasterScenarios";
import type { DisasterScenarioRecord } from "@/types/disaster";

const SAMPLE_SCENARIO: DisasterScenarioRecord = {
  scenario_id: "dis-flood-abc12345",
  scenario_type: "FLOOD",
  name: "Pune Flood Framework",
  location_name: "Pune",
  location_id: "pune:1",
  center_lat: 18.5214,
  center_lon: 73.8545,
  bbox: { south: 18.5064, west: 73.8395, north: 18.5364, east: 73.8695 },
  area_km2: 10.52,
  config_version: "1.0",
  model_version: "flood-placeholder-0.1.0",
  framework_only: true,
  status: "validated",
  config: {
    time_step_s: 10,
    max_duration_s: 3600,
    random_seed: 42,
    max_objects: 500,
    target_update_hz: 1,
    parameters: {},
  },
  input_refs: [
    {
      input_id: "hazard_flood_gauge",
      dataset: "hazard_flood_gauge",
      label: "Historical Flood & River Gauge Dataset",
      source: "None configured",
      available: false,
      provenance: "unavailable",
      unit: "m",
      timestamp: null,
      note: "Not available in Step 6.1.",
    },
  ],
  provenance: "unavailable",
  assumptions: ["Framework skeleton only."],
  limitations: ["Requires Step 6.2 hydrological model."],
  sim_time_s: 0,
  step_count: 0,
  rng_state_digest: "deadbeef01234567",
  active_objects: 0,
  event_count: 1,
  created_at: "2026-12-23T09:00:00+00:00",
  updated_at: "2026-12-23T09:00:00+00:00",
  last_error: null,
};

function makeDisasterMock(
  overrides?: Partial<UseDisasterScenariosResult>,
): UseDisasterScenariosResult {
  return {
    status: {
      module: "disaster",
      stage: "Step 6.1 — Scenario Foundation",
      framework_only: true,
      scenario_count: 1,
      running_scenario_count: 0,
      supported_types: ["FLOOD", "FIRE", "EARTHQUAKE", "EVACUATION"],
      resource_limits: {
        max_duration_s: 86400,
        max_area_km2: 100,
        max_objects: 5000,
        max_concurrent_scenarios: 4,
        max_event_history: 500,
        max_update_hz: 20,
        min_time_step_s: 0.1,
        max_time_step_s: 300,
        execution_mode: "cpu_first",
      },
      approved_ai_tools: ["explain_scenario_config"],
    },
    scenarioTypes: [
      {
        scenario_type: "FLOOD",
        label: "Flood Simulation",
        framework_only: true,
        planned_step: "Step 6.2",
        model_version: "flood-placeholder-0.1.0",
        description: "Placeholder contract for inundation depth.",
        required_inputs: ["terrain_dem"],
        supported_units: { depth: "m" },
        assumptions: ["No physics yet."],
        limitations: ["Needs Step 6.2."],
      },
    ],
    scenarios: [SAMPLE_SCENARIO],
    activeScenario: SAMPLE_SCENARIO,
    events: [
      {
        seq: 1,
        event_type: "scenario_created",
        sim_time_s: 0,
        timestamp: "2026-12-23T09:00:00+00:00",
        message: "Created FLOOD scenario.",
        provenance: "unavailable",
        details: {},
      },
    ],
    validation: null,
    loading: false,
    error: null,
    boundaryVisible: true,
    setBoundaryVisible: vi.fn(),
    selectScenario: vi.fn().mockResolvedValue(undefined),
    refresh: vi.fn().mockResolvedValue(undefined),
    createDefaultScenario: vi.fn().mockResolvedValue(undefined),
    validateActive: vi.fn().mockResolvedValue(undefined),
    runAction: vi.fn().mockResolvedValue(undefined),
    deleteActive: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe("DisasterPanel interactions", () => {
  it("closes and switches tabs", async () => {
    const close = vi.fn();
    render(<DisasterPanel disaster={makeDisasterMock()} locationName="Pune" onClose={close} />);
    await userEvent.click(screen.getByRole("button", { name: "Limits" }));
    await userEvent.click(screen.getByRole("button", { name: "Close disaster panel" }));
    expect(close).toHaveBeenCalledTimes(1);
  });
});
