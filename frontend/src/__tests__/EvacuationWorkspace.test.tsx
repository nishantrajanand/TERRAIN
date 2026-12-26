import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EvacuationWorkspace } from "@/components/disaster/EvacuationWorkspace";
import { DEMAND_FIELDS, newRow, toPayload } from "@/components/disaster/EvacuationForms";
import { buildEvacuationItems } from "@/geography/evacuationItems";
import { EvacuationLayer } from "@/geography/evacuationLayer";
import {
  EVAC_LAYERS, emptyMapData, getEvacuationView, publishEvacuationMap, selectEvacuationItem, setEvacuationLayer,
} from "@/geography/evacuationMapStore";
import { apiRequest } from "@/services/apiClient";

vi.mock("@/services/apiClient", () => ({ apiRequest: vi.fn() }));
const api = vi.mocked(apiRequest);
const line = [[73.85, 18.52], [73.86, 18.52]];

const sample = () => ({
  ...emptyMapData(),
  demand: [{ zone_id: "z1", name: "A", center_lon: 73.85, center_lat: 18.52, person_count: 40, demand_mode: "persons" }],
  shelters: [
    { shelter_id: "s1", name: "Hall", lon: 73.86, lat: 18.52, capacity_persons: 50, approval_status: "USER_DESIGNATED", eligible_for_capacity_assignment: true },
    { shelter_id: "s2", name: "Park", lon: 73.87, lat: 18.52, approval_status: "UNAPPROVED_CANDIDATE" },
  ],
  occupancy: [{ shelter_id: "s1", occupancy_persons: 5, capacity_persons: 50, remaining_capacity_persons: 45 }],
  roads: [
    { edge_id: "m", geometry: line, manual_closure: true, findings: [] },
    { edge_id: "f", geometry: line, is_blocked_by_policy: true, findings: [{ hazard_type: "FIRE", status: "HAZARD_IMPACTED" }] },
    { edge_id: "ok", geometry: line, delay_multiplier: 1, findings: [] },
  ],
  routes: [{ route_id: "r1", zone_id: "z1", shelter_id: "s1", geometry: line, edge_ids: ["e1"], allocated_persons: 5 }],
  vehicles: [{ vehicle_id: "v1", edge_id: "e1", coord: [73.855, 18.52], persons: 3 }],
  bottlenecks: [{ edge_id: "f", queued_now: 4 }],
});

describe("evacuation map items", () => {
  it("builds every layer from backend data and skips passable roads", () => {
    const items = buildEvacuationItems(sample());
    expect(new Set(items.map((i) => i.layer))).toEqual(new Set(EVAC_LAYERS));
    expect(items.some((i) => i.id === "evac:road:ok")).toBe(false);
    expect(items.find((i) => i.id === "evac:demand:z1")?.label).toBe("40 ppl");
    expect(items.find((i) => i.id === "evac:shelter:s1")?.label).toBe("5/50");
    expect(items.find((i) => i.id === "evac:shelter:s2")?.color).toBe("#868e96");
    expect(items.find((i) => i.id === "evac:queue:f")?.label).toBe("4 queued");
  });
  it("omits blank form values instead of sending zero", () => {
    const row = { ...newRow(DEMAND_FIELDS), name: "A", center_lat: "18", center_lon: "73", person_count: "4" };
    expect(toPayload([row], DEMAND_FIELDS, "zone_id", "zone")[0]).not.toHaveProperty("vehicle_count");
    expect(() => toPayload([{ ...row, person_count: "x" }], DEMAND_FIELDS, "zone_id", "zone")).toThrow(/number/);
  });
});

function fakeCesium() {
  const map = new Map<string, any>();
  const added = vi.fn();
  const entities = {
    getById: (id: string) => map.get(id),
    add: (o: any) => { if (map.has(o.id)) throw new Error("duplicate"); added(o.id); const e = { ...o }; map.set(o.id, e); return e; },
    remove: (e: any) => map.delete(e.id),
    removeById: (id: string) => map.delete(id),
    suspendEvents: vi.fn(), resumeEvents: vi.fn(),
  };
  const color = { withAlpha: () => color };
  const Cesium: any = {
    CustomDataSource: class { entities = entities; },
    Color: { fromCssColorString: () => color, WHITE: color, BLACK: color },
    Cartesian3: { fromDegrees: (...a: number[]) => a, fromDegreesArray: (a: number[]) => a },
    Cartesian2: class {},
    ConstantPositionProperty: class { constructor(public value: unknown) {} },
    PolylineDashMaterialProperty: class {},
    HeightReference: { CLAMP_TO_GROUND: 1 },
  };
  const remove = vi.fn();
  const viewer: any = { dataSources: { add: vi.fn(), remove }, scene: {}, isDestroyed: () => false };
  return { Cesium, viewer, map, added, remove };
}

describe("EvacuationLayer", () => {
  beforeEach(() => { publishEvacuationMap(null); EVAC_LAYERS.forEach((n) => setEvacuationLayer(n, true)); });

  it("clamps, toggles, moves vehicles without recreating them, and cleans up", () => {
    const f = fakeCesium();
    const layer = new EvacuationLayer(f.Cesium, f.viewer);
    publishEvacuationMap(sample());
    expect(f.map.get("evac:route:r1").polyline.clampToGround).toBe(true);
    expect(f.map.get("evac:vehicle:v1").point.heightReference).toBe(1);
    const count = f.added.mock.calls.length;
    publishEvacuationMap(sample());
    expect(f.added).toHaveBeenCalledTimes(count);
    const moved = sample();
    moved.vehicles[0]!.coord = [73.858, 18.52];
    publishEvacuationMap(moved);
    expect(f.added).toHaveBeenCalledTimes(count);
    expect(f.map.get("evac:vehicle:v1").position.value).toEqual([73.858, 18.52]);
    for (const name of EVAC_LAYERS) {
      setEvacuationLayer(name, false);
      const item = buildEvacuationItems(moved).find((i) => i.layer === name)!;
      expect(f.map.get(item.id).show).toBe(false);
    }
    publishEvacuationMap({ ...moved, vehicles: [] });
    expect(f.map.has("evac:vehicle:v1")).toBe(false);
    publishEvacuationMap(null);
    expect(f.map.size).toBe(0);
    layer.dispose();
    publishEvacuationMap(sample());
    expect(f.map.size).toBe(0);
    expect(f.remove).toHaveBeenCalledOnce();
  });
});

const scenario: any = { scenario_id: "evac-1", scenario_type: "EVACUATION", location_name: "Pune" };
let simStatus = "paused";
let stale: string | null = null;
function respond(path: string): any {
  if (path.includes("/simulation/state")) return { status: simStatus, stale_reason: stale, sim_time_s: 10, step_count: 10, vehicles_in_transit: 1, vehicles: sample().vehicles };
  if (path.endsWith("/demand")) return { zones: sample().demand };
  if (path.endsWith("/shelters")) return { shelters: sample().shelters };
  if (path.includes("/roads")) return { roads: sample().roads };
  if (path.endsWith("/allocation")) return { status: "COMPLETED", summary: {}, outcomes: [] };
  if (path.endsWith("/allocation/routes")) return { routes: sample().routes };
  if (path.endsWith("/diagnostics")) return {};
  if (path.endsWith("/analytics")) return { shelters: sample().occupancy, bottlenecks: [] };
  return {};
}

describe("EvacuationWorkspace", () => {
  beforeEach(() => {
    simStatus = "paused";
    stale = null;
    publishEvacuationMap(null);
    api.mockReset();
    api.mockImplementation(async (path: string) => respond(path));
  });
  const open = async () => {
    const view = render(<EvacuationWorkspace scenario={scenario} scenarios={[]} />);
    await act(async () => {});
    await userEvent.click(screen.getByRole("tab", { name: "Simulation" }));
    return view;
  };
  const posts = () => api.mock.calls.filter(([, o]) => o?.method === "POST").map(([p]) => p.split("/simulation/")[1]);

  it("publishes backend state and clears it on unmount", async () => {
    const view = await open();
    expect(getEvacuationView().data?.vehicles).toHaveLength(1);
    view.unmount();
    expect(getEvacuationView().data).toBeNull();
  });
  it("enables lifecycle controls by status and calls their endpoints", async () => {
    await open();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Pause" })).toBeDisabled();
    for (const name of ["Resume", "Step", "Reset", "Stop"]) await userEvent.click(screen.getByRole("button", { name }));
    expect(posts()).toEqual(["resume", "step", "reset", "stop"]);
  });
  it("flags a stale simulation and removes its vehicles", async () => {
    stale = "Hazard changed.";
    await open();
    expect(screen.getByRole("alert")).toHaveTextContent("Hazard changed.");
    expect(getEvacuationView().data?.vehicles).toEqual([]);
  });
  it("shows API errors and blocks a second request while one is pending", async () => {
    await open();
    let reject!: (e: Error) => void;
    api.mockImplementation((path: string, o?: RequestInit) =>
      o?.method === "POST" ? new Promise((_, r) => { reject = r; }) : Promise.resolve(respond(path)));
    await userEvent.click(screen.getByRole("button", { name: "Step" }));
    expect(screen.getByText("Working…")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Step" }));
    expect(posts()).toEqual(["step"]);
    await act(async () => reject(new Error("Simulation expired")));
    expect(screen.getByRole("alert")).toHaveTextContent("Simulation expired");
  });
  it("inspects the item selected on the map", async () => {
    await open();
    act(() => selectEvacuationItem("evac:shelter:s1"));
    expect(screen.getByRole("region", { name: "Map selection" })).toHaveTextContent("remaining: 45") ;
  });
});
