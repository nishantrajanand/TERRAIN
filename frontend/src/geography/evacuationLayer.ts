import { buildEvacuationItems, type EvacItem } from "@/geography/evacuationItems";
import { subscribeEvacuationMap, type EvacuationView } from "@/geography/evacuationMapStore";
import type { CesiumModule } from "@/geography/layerBuilder";

type Entity = import("cesium").Entity;

/** Entity-per-item layer: unchanged items are left alone, vehicles only move. */
export class EvacuationLayer {
  private source: import("cesium").CustomDataSource | null = null;
  private readonly signatures = new Map<string, string>();
  private readonly unsubscribe: () => void = () => undefined;
  private disposed = false;

  constructor(private readonly Cesium: CesiumModule, private readonly viewer: import("cesium").Viewer) {
    if (!viewer.dataSources || !Cesium.CustomDataSource) return;
    this.source = new Cesium.CustomDataSource("evacuation");
    void viewer.dataSources.add(this.source);
    this.unsubscribe = subscribeEvacuationMap((view) => this.render(view));
  }

  private render({ data, visible, selected }: EvacuationView): void {
    if (this.viewer.isDestroyed?.()) return;
    if (this.disposed || !this.source) return;
    const entities = this.source.entities;
    const items = data ? buildEvacuationItems(data) : [];
    const seen = new Set<string>();
    entities.suspendEvents();
    for (const item of items) {
      seen.add(item.id);
      const picked = item.id === selected;
      const moving = item.layer === "vehicles";
      const signature = JSON.stringify([item.color, item.size, item.dashed, item.label, item.line, item.polygon,
        moving ? null : item.point, picked]);
      let entity = entities.getById(item.id);
      if (entity && this.signatures.get(item.id) !== signature) {
        entities.remove(entity);
        entity = undefined;
      }
      if (!entity) {
        entity = entities.add(this.describe(item, picked)) as Entity;
        this.signatures.set(item.id, signature);
      } else if (moving) {
        entity.position = new this.Cesium.ConstantPositionProperty(this.Cesium.Cartesian3.fromDegrees(...item.point!));
      }
      entity.show = visible[item.layer];
    }
    for (const id of Array.from(this.signatures.keys())) {
      if (seen.has(id)) continue;
      entities.removeById(id);
      this.signatures.delete(id);
    }
    entities.resumeEvents();
    this.viewer.scene.requestRender?.();
  }

  private describe(item: EvacItem, picked: boolean): import("cesium").Entity.ConstructorOptions {
    const C = this.Cesium;
    const color = C.Color.fromCssColorString(item.color);
    const options: import("cesium").Entity.ConstructorOptions = { id: item.id, name: item.title };
    const degrees = (line: number[][]) => C.Cartesian3.fromDegreesArray(line.flatMap((c) => [c[0]!, c[1]!]));
    if (item.line && item.line.length > 1) {
      options.polyline = {
        positions: degrees(item.line), clampToGround: true, width: (item.size ?? 3) + (picked ? 3 : 0),
        material: item.dashed ? new C.PolylineDashMaterialProperty({ color }) : color,
      };
    }
    if (item.polygon) options.polygon = { hierarchy: degrees(item.polygon) as any, material: color.withAlpha(0.18) };
    if (item.point) {
      options.position = C.Cartesian3.fromDegrees(...item.point);
      options.point = {
        pixelSize: (item.size ?? 8) + (picked ? 5 : 0), color, outlineColor: C.Color.WHITE, outlineWidth: 1,
        heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY,
      };
      if (item.label) {
        options.label = {
          text: item.label, font: "11px sans-serif", fillColor: C.Color.BLACK, showBackground: true,
          backgroundColor: C.Color.WHITE.withAlpha(0.85), pixelOffset: new C.Cartesian2(0, -18),
          heightReference: C.HeightReference.CLAMP_TO_GROUND, disableDepthTestDistance: Number.POSITIVE_INFINITY,
        };
      }
    }
    return options;
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.unsubscribe();
    this.signatures.clear();
    if (this.source && !this.viewer.isDestroyed()) this.viewer.dataSources.remove(this.source, true);
    this.source = null;
  }
}
