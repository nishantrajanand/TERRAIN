import { EvacuationLayer } from "@/geography/evacuationLayer";
import type { CesiumModule } from "@/geography/layerBuilder";
import type { DisasterScenarioRecord, DisasterType } from "@/types/disaster";

export type DisasterLayerSlot = "flood" | "fire" | "earthquake" | "evacuation";

const SCENARIO_COLORS: Record<DisasterType, string> = {
  FLOOD: "#0284c7",
  FIRE: "#ea580c",
  EARTHQUAKE: "#b45309",
  EVACUATION: "#4f46e5",
};

/**
 * Dedicated CesiumJS disaster visualization layer manager (Step 6.1).
 *
 * Registers clean extension slots for future Steps 6.2-6.5 (flood, fire, earthquake, evacuation).
 * In Step 6.1 it renders ONLY the selected scenario bounding-box outline and center marker —
 * NEVER fabricated flood depths, fire spread, earthquake shaking, or evacuation routes.
 */
export class DisasterLayerController {
  private readonly Cesium: CesiumModule;
  private readonly viewer: import("cesium").Viewer;
  private readonly boundaryLines: import("cesium").PolylineCollection;
  private readonly markers: import("cesium").PointPrimitiveCollection;
  private readonly registeredSlots: Map<DisasterLayerSlot, () => void> = new Map();
  private disposed = false;
  private readonly evacuation: EvacuationLayer;

  constructor(Cesium: CesiumModule, viewer: import("cesium").Viewer) {
    this.Cesium = Cesium;
    this.viewer = viewer;
    this.boundaryLines = new Cesium.PolylineCollection();
    this.markers = new Cesium.PointPrimitiveCollection();
    viewer.scene.primitives.add(this.boundaryLines);
    viewer.scene.primitives.add(this.markers);
    this.evacuation = new EvacuationLayer(Cesium, viewer);
  }

  /** Extension point for future Step 6.2-6.5 hazard layers with guaranteed cleanup. */
  public registerSlot(slot: DisasterLayerSlot, cleanupFn: () => void): void {
    const existing = this.registeredSlots.get(slot);
    if (existing) existing();
    this.registeredSlots.set(slot, cleanupFn);
  }

  public clearSlot(slot: DisasterLayerSlot): void {
    const fn = this.registeredSlots.get(slot);
    if (fn) {
      try {
        fn();
      } catch {
        // Ignore teardown errors during viewer destruction.
      }
      this.registeredSlots.delete(slot);
    }
  }

  public update(scenario: DisasterScenarioRecord | null, visible: boolean): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    this.boundaryLines.removeAll();
    this.markers.removeAll();

    if (!scenario || !visible) return;

    const Cesium = this.Cesium;
    const { south, west, north, east } = scenario.bbox;
    const color = Cesium.Color.fromCssColorString(SCENARIO_COLORS[scenario.scenario_type]);

    this.boundaryLines.add({
      id: `disaster_bbox:${scenario.scenario_id}`,
      positions: Cesium.Cartesian3.fromDegreesArrayHeights([
        west, south, 25,
        east, south, 25,
        east, north, 25,
        west, north, 25,
        west, south, 25,
      ]),
      width: 3,
      material: Cesium.Material.fromType("PolylineDash", {
        color: color.withAlpha(0.95),
        dashLength: 16,
      }),
    });

    this.markers.add({
      id: `disaster_marker:${scenario.scenario_id}`,
      position: Cesium.Cartesian3.fromDegrees(scenario.center_lon, scenario.center_lat, 45),
      pixelSize: 12,
      color,
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 2,
      disableDepthTestDistance: Number.POSITIVE_INFINITY,
    });
  }

  public dispose(): void {
    this.disposed = true;
    this.evacuation.dispose();
    for (const slot of Array.from(this.registeredSlots.keys())) {
      this.clearSlot(slot);
    }
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.boundaryLines);
        this.viewer.scene.primitives.remove(this.markers);
      } catch {
        // Ignore if already detached.
      }
    }
    for (const coll of [this.boundaryLines, this.markers]) {
      try {
        if (!coll.isDestroyed()) coll.destroy();
      } catch {
        // Ignore if destroyed by viewer.destroy().
      }
    }
  }
}
