/** Shared state between the evacuation workspace and the Cesium layer. Backend data only. */
type Row = Record<string, any>;

export interface EvacuationMapData {
  demand: Row[];
  shelters: Row[];
  /** simulation/analytics shelters (occupancy) */
  occupancy: Row[];
  roads: Row[];
  routes: Row[];
  vehicles: Row[];
  bottlenecks: Row[];
}
export const EVAC_LAYERS = ["demand", "shelters", "routes", "closures", "restrictions", "vehicles", "queues"] as const;
export type EvacLayerName = (typeof EVAC_LAYERS)[number];
export interface EvacuationView {
  data: EvacuationMapData | null;
  visible: Record<EvacLayerName, boolean>;
  selected: string | null;
}

export const emptyMapData = (): EvacuationMapData =>
  ({ demand: [], shelters: [], occupancy: [], roads: [], routes: [], vehicles: [], bottlenecks: [] });
const allVisible = () => Object.fromEntries(EVAC_LAYERS.map((n) => [n, true])) as Record<EvacLayerName, boolean>;

let view: EvacuationView = { data: null, visible: allVisible(), selected: null };
const listeners = new Set<(v: EvacuationView) => void>();
function update(patch: Partial<EvacuationView>): void {
  view = { ...view, ...patch };
  listeners.forEach((l) => l(view));
}

export const publishEvacuationMap = (data: EvacuationMapData | null) =>
  update(data ? { data } : { data: null, selected: null });
export const setEvacuationLayer = (name: EvacLayerName, on: boolean) =>
  update({ visible: { ...view.visible, [name]: on } });
export const selectEvacuationItem = (selected: string | null) => update({ selected });
export const getEvacuationView = () => view;
export function subscribeEvacuationMap(listener: (v: EvacuationView) => void): () => void {
  listeners.add(listener);
  listener(view);
  return () => void listeners.delete(listener);
}
