import type { CesiumModule } from "@/geography/layerBuilder";
import type {
  DepthCategory,
  FloodExposureSummary,
  FloodExtentResponse,
  FloodFlowResponse,
  FloodLayerToggles,
} from "@/types/flood";

const DEPTH_COLOR_MAP: Record<DepthCategory, string> = {
  none: "#cbd5e1",
  shallow: "#bae6fd",
  moderate: "#38bdf8",
  significant: "#0284c7",
  deep: "#1e3a8a",
};

/**
 * Dedicated Step 6.2 CesiumJS flood visualization controller.
 * Renders:
 * - Translucent terrain-following flood extent cells (depth-colored or uniform water blue)
 * - Subsampled D8 flow-direction arrows
 * - Exposed building & road screening markers (never asserts collapse or closure)
 * Safe `.isDestroyed()` cleanup on dispose or scenario/city switch.
 */
export class FloodLayerController {
  private readonly Cesium: CesiumModule;
  private readonly viewer: import("cesium").Viewer;
  private readonly sampleGround: (lat: number, lon: number) => number;
  private readonly flowLines: import("cesium").PolylineCollection;
  private readonly exposurePoints: import("cesium").PointPrimitiveCollection;
  private extentPrimitive: import("cesium").GroundPrimitive | null = null;
  private disposed = false;
  private unwatch: (undefined | (() => void))[] = [];

  private stopWatching(): void {
    this.unwatch.forEach((off) => off?.());
    this.unwatch = [];
  }

  constructor(
    Cesium: CesiumModule,
    viewer: import("cesium").Viewer,
    sampleGround?: (lat: number, lon: number) => number,
  ) {
    this.Cesium = Cesium;
    this.viewer = viewer;
    this.sampleGround = sampleGround ?? (() => 0);
    this.flowLines = new Cesium.PolylineCollection();
    this.exposurePoints = new Cesium.PointPrimitiveCollection();
    viewer.scene.primitives.add(this.flowLines);
    viewer.scene.primitives.add(this.exposurePoints);
  }

  private clearExtent(): void {
    if (!this.extentPrimitive) return;
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.extentPrimitive);
      } catch {
        // Ignore teardown race.
      }
    }
    try {
      if (!this.extentPrimitive.isDestroyed()) this.extentPrimitive.destroy();
    } catch {
      // Ignore if destroyed by viewer.destroy().
    }
    this.extentPrimitive = null;
  }

  public update(params: {
    extent: FloodExtentResponse | null;
    flow: FloodFlowResponse | null;
    exposure: FloodExposureSummary | null;
    toggles: FloodLayerToggles;
    buildingCoords?: Map<string, { lat: number; lon: number }>;
    roadCoords?: Map<string, { lat: number; lon: number }>;
    onStatus?: (status: string | null) => void;
  }): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    const { extent, flow, exposure, toggles, buildingCoords, roadCoords } = params;
    const Cesium = this.Cesium;

    this.clearExtent();
    this.stopWatching();
    const report = params.onStatus ?? (() => {});
    report(!extent ? null : !toggles.extent ? "Map: flood layer is switched off." :
      extent.cells.length === 0 ? "Map: nothing to draw (no inundated cells)." : "Map: building flood geometry…");
    this.flowLines.removeAll();
    this.exposurePoints.removeAll();

    // 1. Flood extent / estimated water depth cells draped onto terrain.
    if (toggles.extent && extent && extent.cells.length > 0) {
      const instances: import("cesium").GeometryInstance[] = [];
      for (const c of extent.cells) {
        if (![c.west, c.south, c.east, c.north].every(Number.isFinite) || c.east <= c.west || c.north <= c.south) continue;
        const css = toggles.depthColors ? DEPTH_COLOR_MAP[c.category] : "#0284c7";
        const alpha = toggles.depthColors
          ? c.category === "deep"
            ? 0.56
            : c.category === "significant"
              ? 0.46
              : c.category === "moderate"
                ? 0.36
                : 0.25
          : 0.34;
        instances.push(
          new Cesium.GeometryInstance({
            id: `flood_cell:${c.row}:${c.col}`,
            geometry: new Cesium.RectangleGeometry({
              rectangle: Cesium.Rectangle.fromDegrees(c.west, c.south, c.east, c.north),
            }),
            attributes: {
              color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                Cesium.Color.fromCssColorString(css).withAlpha(alpha),
              ),
            },
          }),
        );
      }
      try {
        this.extentPrimitive = new Cesium.GroundPrimitive({
          geometryInstances: instances,
          appearance: new Cesium.PerInstanceColorAppearance({ flat: true, translucent: true }),
          // BOTH: the globe is hidden while photorealistic 3D tiles are active.
          classificationType: Cesium.ClassificationType.BOTH,
          asynchronous: true,
        });
        this.viewer.scene.primitives.add(this.extentPrimitive);
        const primitive = this.extentPrimitive;
        const skipped = extent.cells.length - instances.length;
        const failed = this.viewer.scene.renderError?.addEventListener((_: unknown, err: unknown) =>
          report(`Map rendering failed: ${err instanceof Error ? err.message : String(err)}`));
        const built = this.viewer.scene.postRender?.addEventListener(() => {
          if (!primitive.ready) return;
          report(`Map: ${instances.length} flood shapes built${skipped ? `, ${skipped} invalid skipped` : ""}.`);
          built?.();
        });
        this.unwatch = [failed, built];
      } catch (err) {
        this.clearExtent();
        report(`Map rendering failed: ${err instanceof Error ? err.message : String(err)}`);
      }
    }

    // 2. Restrained D8 flow-direction indicators.
    if (toggles.flowDirections && flow && flow.vectors.length > 0) {
      for (const v of flow.vectors) {
        const elev0 = this.sampleGround(v.lat, v.lon) + 12;
        const elev1 = this.sampleGround(v.to_lat, v.to_lon) + 12;
        this.flowLines.add({
          positions: Cesium.Cartesian3.fromDegreesArrayHeights([
            v.lon, v.lat, elev0,
            v.to_lon, v.to_lat, elev1,
          ]),
          width: 1.8,
          material: Cesium.Material.fromType("Color", {
            color: Cesium.Color.fromCssColorString("#0369a1").withAlpha(0.75),
          }),
        });
      }
    }

    // 3. Exposed buildings & roads markers (screening exposure only).
    if (exposure) {
      if (toggles.buildingExposure && buildingCoords) {
        for (const b of exposure.buildings) {
          if (!b.exposed) continue;
          const pt = buildingCoords.get(b.building_id);
          if (!pt) continue;
          const color =
            b.exposure_category === "high"
              ? "#dc2626"
              : b.exposure_category === "moderate"
                ? "#f97316"
                : "#eab308";
          this.exposurePoints.add({
            id: `flood_bldg:${b.building_id}`,
            position: Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, this.sampleGround(pt.lat, pt.lon) + 22),
            pixelSize: 9,
            color: Cesium.Color.fromCssColorString(color),
            outlineColor: Cesium.Color.WHITE,
            outlineWidth: 1.5,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          });
        }
      }
      if (toggles.roadExposure && roadCoords) {
        for (const r of exposure.roads) {
          if (!r.exposed) continue;
          const pt = roadCoords.get(r.road_id);
          if (!pt) continue;
          this.exposurePoints.add({
            id: `flood_road:${r.road_id}`,
            position: Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, this.sampleGround(pt.lat, pt.lon) + 14),
            pixelSize: 7,
            color: Cesium.Color.fromCssColorString("#0ea5e9"),
            outlineColor: Cesium.Color.fromCssColorString("#0f172a"),
            outlineWidth: 1,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          });
        }
      }
    }
  }

  public dispose(): void {
    this.disposed = true;
    this.stopWatching();
    this.clearExtent();
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.flowLines);
        this.viewer.scene.primitives.remove(this.exposurePoints);
      } catch {
        // Ignore.
      }
    }
    for (const coll of [this.flowLines, this.exposurePoints]) {
      try {
        if (!coll.isDestroyed()) coll.destroy();
      } catch {
        // Ignore if destroyed by viewer.destroy().
      }
    }
  }
}
