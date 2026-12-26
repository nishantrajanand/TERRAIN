import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { TrafficAnalyticsView } from "@/components/traffic/TrafficAnalyticsView";
import { TrafficPanel } from "@/components/traffic/TrafficPanel";
import type { UseTrafficSimulationResult } from "@/hooks/useTrafficSimulation";
import type { AreaDataResponse } from "@/types/geography";

vi.mock("echarts", () => ({
  init: () => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  }),
}));

function makeTrafficMock(overrides?: Partial<UseTrafficSimulationResult>): UseTrafficSimulationResult {
  return {
    status: {
      module: "traffic",
      active_engine: "native",
      sumo: {
        available: false,
        sumo_path: null,
        sumo_gui_path: null,
        netconvert_path: null,
        message: "SUMO not installed.",
      },
      network_built: true,
      network_summary: {
        built: true,
        location_name: "Pune",
        node_count: 140,
        edge_count: 260,
        intersection_count: 24,
        signalized_intersection_count: 12,
        total_length_km: 18.4,
        oneway_edge_count: 40,
        bridge_edge_count: 6,
        connected_components: 2,
        largest_component_nodes: 132,
        verified_speed_edges: 0,
        estimated_speed_edges: 260,
        verified_lane_edges: 0,
        estimated_lane_edges: 260,
        road_class_counts: { primary: 40, secondary: 80 },
        source: "OpenFreeMap (OpenMapTiles)",
        signal_note: "Simulated timings.",
        warnings: [],
      },
      simulation_status: "running",
      sim_time_s: 12.5,
      approved_ai_tools: ["get_traffic_overview"],
      data_label: "simulated",
    },
    networkSummary: {
      built: true,
      location_name: "Pune",
      node_count: 140,
      edge_count: 260,
      intersection_count: 24,
      signalized_intersection_count: 12,
      total_length_km: 18.4,
      oneway_edge_count: 40,
      bridge_edge_count: 6,
      connected_components: 2,
      largest_component_nodes: 132,
      verified_speed_edges: 0,
      estimated_speed_edges: 260,
      verified_lane_edges: 0,
      estimated_lane_edges: 260,
      road_class_counts: { primary: 40, secondary: 80 },
      source: "OpenFreeMap (OpenMapTiles)",
      signal_note: "Simulated timings.",
      warnings: [],
    },
    simState: {
      status: "running",
      engine: "native",
      data_label: "simulated",
      sim_time_s: 12.5,
      duration_s: 600,
      step_size_s: 0.5,
      seed: 42,
      demand_level: "medium",
      overview: {
        active_vehicles: 48,
        total_generated_vehicles: 52,
        completed_vehicles: 4,
        avg_speed_kph: 28.4,
        avg_travel_time_s: 42.0,
        avg_wait_s: 5.5,
        congested_edge_count: 3,
        total_flow_vph: 180,
        congestion_ratio: 0.08,
        max_queue_length: 4,
      },
      vehicles: [
        {
          id: "v:0001",
          vehicle_type: "car",
          status: "moving",
          current_edge_id: "e:1",
          current_road_name: "Main Ave",
          origin_node: "n:1",
          destination_node: "n:2",
          lat: 18.5214,
          lon: 73.8545,
          heading_deg: 90,
          speed_mps: 8.5,
          speed_kph: 30.6,
          waiting_s: 1.5,
          travel_time_s: 12.0,
          remaining_distance_m: 320,
          eta_s: 36,
          route_edge_ids: ["e:1"],
        },
      ],
      roads: [
        {
          edge_id: "e:1",
          name: "Main Ave",
          road_class: "primary",
          geometry: [[73.85, 18.52], [73.86, 18.52]],
          length_m: 400,
          lanes: 2,
          speed_limit_kph: 50,
          vehicle_count: 6,
          avg_speed_kph: 22.0,
          density_vpk: 15.0,
          capacity_vph: 2300,
          utilization: 0.65,
          congestion_level: "heavy",
          queue_length: 2,
          is_oneway: false,
        },
      ],
      intersections: [
        {
          intersection_id: "n:18.52000:73.85150",
          lat: 18.52,
          lon: 73.8515,
          phase_a_state: "green",
          phase_b_state: "red",
          cycle_remaining_s: 14,
          queue_length: 3,
          avg_wait_s: 6.2,
          throughput: 18,
          timing_source: "simulated",
        },
      ],
      notice: "Simulated traffic.",
    },
    analytics: null,
    loading: false,
    error: null,
    playbackSpeed: 1,
    demandLevel: "medium",
    customCount: 60,
    seed: 42,
    durationS: 600,
    trafficVisible: true,
    congestionVisible: true,
    signalsVisible: true,
    selectedVehicleId: "v:0001",
    selectedEdgeId: null,
    selectedIntersectionId: null,
    setPlaybackSpeed: vi.fn(),
    setDemandLevel: vi.fn(),
    setCustomCount: vi.fn(),
    setSeed: vi.fn(),
    setDurationS: vi.fn(),
    setTrafficVisible: vi.fn(),
    setCongestionVisible: vi.fn(),
    setSignalsVisible: vi.fn(),
    setSelectedVehicleId: vi.fn(),
    setSelectedEdgeId: vi.fn(),
    setSelectedIntersectionId: vi.fn(),
    refreshStatus: vi.fn(async () => {}),
    buildNetwork: vi.fn(async () => {}),
    start: vi.fn(async () => {}),
    pause: vi.fn(async () => {}),
    resume: vi.fn(async () => {}),
    stop: vi.fn(async () => {}),
    stepOnce: vi.fn(async () => {}),
    reset: vi.fn(async () => {}),
    refreshAnalytics: vi.fn(async () => {}),
    ...overrides,
  };
}

describe("Step 4 TrafficPanel", () => {
  it("labels simulated data, displays network metrics, and switches sub-tabs cleanly", async () => {
    const traffic = makeTrafficMock();
    const user = userEvent.setup();
    render(
      <TrafficPanel
        traffic={traffic}
        areaData={{ roads: [{ id: "r1" }] } as AreaDataResponse}
        locationName="Pune"
        onClose={() => {}}
        onOpenAnalytics={() => {}}
      />,
    );

    expect(screen.getByText("SIMULATED")).toBeInTheDocument();
    expect(screen.getByText("140 nodes / 260 edges")).toBeInTheDocument();
    expect(screen.getByText("28.4 km/h")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Roads" }));
    expect(screen.getByText("Main Ave")).toBeInTheDocument();
    expect(screen.getByText("heavy")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Vehicle" }));
    expect(screen.getByText("v:0001")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Signals" }));
    expect(screen.getByText("n:18.52000:73.85150")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Pause traffic simulation" }));
    expect(traffic.pause).toHaveBeenCalled();
  });
});

describe("Step 4 TrafficAnalyticsView", () => {
  it("shows honest empty state before any simulation runs", () => {
    render(
      <TrafficAnalyticsView analytics={null} onRefresh={() => {}} onBackToMap={() => {}} />,
    );
    expect(screen.getByText(/No simulation data recorded yet/i)).toBeInTheDocument();
  });

  it("renders all 5 ECharts sections when simulation history is present", () => {
    render(
      <TrafficAnalyticsView
        analytics={{
          data_label: "simulated",
          status: "running",
          sim_time_s: 20,
          seed: 42,
          demand_level: "medium",
          overview: {
            active_vehicles: 40,
            total_generated_vehicles: 48,
            completed_vehicles: 8,
            avg_speed_kph: 26.5,
            avg_travel_time_s: 38.0,
            avg_wait_s: 4.5,
            congested_edge_count: 2,
            total_flow_vph: 140,
            congestion_ratio: 0.05,
            max_queue_length: 3,
          },
          history: [
            {
              sim_time_s: 0,
              avg_speed_kph: 30,
              active_vehicles: 30,
              completed_vehicles: 0,
              traffic_flow_vph: 0,
              congestion_ratio: 0.02,
              avg_travel_time_s: 0,
              avg_wait_s: 0,
              max_queue_length: 0,
            },
            {
              sim_time_s: 20,
              avg_speed_kph: 26.5,
              active_vehicles: 40,
              completed_vehicles: 8,
              traffic_flow_vph: 140,
              congestion_ratio: 0.05,
              avg_travel_time_s: 38,
              avg_wait_s: 4.5,
              max_queue_length: 3,
            },
          ],
          congestion_distribution: { free: 200, moderate: 12, heavy: 2, severe: 0 },
          vehicle_type_distribution: { car: 30, motorcycle: 10, bus: 3, truck: 4, emergency: 1 },
          top_congested_roads: [],
          top_queue_intersections: [],
          notice: "Simulated.",
        }}
        onRefresh={() => {}}
        onBackToMap={() => {}}
      />,
    );

    expect(screen.getByText("Average Speed Over Time (km/h)")).toBeInTheDocument();
    expect(screen.getByText("Traffic Volume & Flow Over Time")).toBeInTheDocument();
    expect(screen.getByText("Congestion Ratio Over Time (%)")).toBeInTheDocument();
    expect(screen.getByText("Average Travel & Wait Time (s)")).toBeInTheDocument();
    expect(screen.getByText("Vehicle Category Distribution")).toBeInTheDocument();
  });
});
