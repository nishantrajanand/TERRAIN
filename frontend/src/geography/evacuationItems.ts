import type { EvacuationMapData, EvacLayerName } from "@/geography/evacuationMapStore";

export interface EvacItem {
  id: string;
  layer: EvacLayerName;
  title: string;
  details: [string, unknown][];
  color: string;
  point?: [number, number];
  line?: number[][];
  polygon?: number[][];
  label?: string;
  size?: number;
  dashed?: boolean;
}

const MAX_RESTRICTIONS = 500;
const HAZARD_COLORS: Record<string, string> = { FLOOD: "#1d6fb8", FIRE: "#d9480f", EARTHQUAKE: "#8a5a00", OTHER: "#a61e4d" };

/** Pure mapping from backend responses to drawable, inspectable items. */
export function buildEvacuationItems(d: EvacuationMapData): EvacItem[] {
  const items: EvacItem[] = [];
  for (const z of d.demand) {
    const count = z.demand_mode === "vehicles" ? z.vehicle_count : z.person_count;
    items.push({
      id: `evac:demand:${z.zone_id}`, layer: "demand", title: `Demand zone ${z.name}`, color: "#e8590c",
      point: [z.center_lon, z.center_lat], polygon: z.polygon ?? undefined, size: 12,
      label: count == null ? "?" : `${count} ${z.demand_mode === "vehicles" ? "veh" : "ppl"}`,
      details: [["persons", z.person_count], ["vehicles", z.vehicle_count], ["departure", z.departure_profile],
        ["source", z.source]],
    });
  }
  for (const s of d.shelters) {
    const sim = d.occupancy.find((o) => o.shelter_id === s.shelter_id);
    const approved = s.approval_status !== "UNAPPROVED_CANDIDATE";
    items.push({
      id: `evac:shelter:${s.shelter_id}`, layer: "shelters", title: `Shelter ${s.name}`,
      color: !approved ? "#868e96" : s.eligible_for_capacity_assignment ? "#2b8a3e" : "#e67700",
      point: [s.lon, s.lat], size: approved ? 15 : 10,
      label: sim ? `${sim.occupancy_persons}/${sim.capacity_persons}` : String(s.capacity_persons ?? "?"),
      details: [["approval", s.approval_status], ["operational", s.operational_status],
        ["eligible", s.eligible_for_capacity_assignment], ["capacity", s.capacity_persons],
        ["occupancy (simulated)", sim?.occupancy_persons],
        ["remaining", sim?.remaining_capacity_persons], ["snap", s.snap_status], ["hazard", s.hazard_status]],
    });
  }
  let restrictions = 0;
  for (const r of d.roads) {
    const closed = r.manual_closure || r.is_blocked_by_policy;
    if (!closed && !(r.delay_multiplier > 1)) continue;
    if (!closed && ++restrictions > MAX_RESTRICTIONS) continue;
    const hazards: string[] = (r.findings ?? []).filter((f: any) => f.status !== "PASSABLE_SCREENED")
      .map((f: any) => f.hazard_type);
    items.push({
      id: `evac:road:${r.edge_id}`, layer: r.manual_closure ? "closures" : "restrictions",
      title: r.road_name || r.edge_id, line: r.geometry,
      color: r.manual_closure ? "#212529" : (HAZARD_COLORS[hazards[0] ?? "OTHER"] ?? "#a61e4d"),
      size: closed ? 5 : 3, dashed: !closed,
      details: [["edge", r.edge_id], ["status", r.overall_status], ["manual closure", r.manual_closure],
        ["closed by policy", r.is_blocked_by_policy], ["hazards", hazards.join(", ") || "none"]],
    });
  }
  const occupied = new Set(d.vehicles.map((v) => v.edge_id));
  for (const r of d.routes) {
    const active = (r.edge_ids ?? []).some((e: string) => occupied.has(e));
    items.push({
      id: `evac:route:${r.route_id}`, layer: "routes", title: `Route ${r.zone_id} to ${r.shelter_id}`,
      line: r.geometry, size: active ? 4 : 2,
      color: r.uncertain_edge_count > 0 ? "#b08900" : active ? "#1c4ed8" : "#748ffc",
      details: [["cohort", r.cohort_id], ["persons", r.allocated_persons], ["vehicles", r.allocated_vehicles],
        ["distance m (derived)", r.distance_m], ["travel s (estimated)", r.estimated_travel_time_s],
        ["uncertain edges", r.uncertain_edge_count]],
    });
  }
  for (const v of d.vehicles) {
    if (!v.coord) continue;
    items.push({
      id: `evac:vehicle:${v.vehicle_id}`, layer: "vehicles", title: `Vehicle ${v.vehicle_id} (simulated)`,
      color: "#f76707", point: [v.coord[0], v.coord[1]], size: 7,
      details: [["persons", v.persons], ["edge", v.edge_id]],
    });
  }
  for (const b of d.bottlenecks) {
    if (!(b.queued_now > 0)) continue;
    const line: number[][] | undefined = d.roads.find((r) => r.edge_id === b.edge_id)?.geometry;
    const end = line?.[line.length - 1] ?? d.vehicles.find((v) => v.edge_id === b.edge_id)?.coord;
    if (!end) continue;
    items.push({
      id: `evac:queue:${b.edge_id}`, layer: "queues", title: `Queue on ${b.edge_id}`, color: "#c92a2a",
      point: [end[0]!, end[1]!], size: 11, label: `${b.queued_now} queued`,
      details: [["queued now", b.queued_now], ["max queue", b.max_queue], ["total delay s", b.total_delay_s],
        ["passed", b.vehicles_passed]],
    });
  }
  return items;
}
