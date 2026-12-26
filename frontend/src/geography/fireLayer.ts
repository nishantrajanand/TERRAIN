import type { CesiumModule } from "@/geography/layerBuilder";
import type {
  FireExposureSummary,
  FireHeatResponse,
  FireIgnitionPoint,
  FireLayerToggles,
  FireSpreadResponse,
  HeatCategory,
} from "@/types/fire";

const HEAT_COLORS: Record<HeatCategory, string> = {
  none: "#cbd5e1",
  low: "#fde68a",
  moderate: "#fdba74",
  high: "#f97316",
  extreme: "#dc2626",
};

/**
 * Dedicated Step 6.3 CesiumJS fire & heat screening visualization controller.
 *
 * Uses batched GroundPrimitive instances + PolylineCollection + PointPrimitiveCollection
 * so hundreds of simulation cells render in minimal draw calls without stalling the UI thread.
 * Safe `.isDestroyed()` guards guarantee clean teardown on reset, scenario switch, or city switch.
 */
export class FireLayerController {
  private readonly Cesium: CesiumModule;
  private readonly viewer: import("cesium").Viewer;
  private readonly sampleGround: (lat: number, lon: number) => number;
  private readonly windLines: import("cesium").PolylineCollection;
  private readonly markers: import("cesium").PointPrimitiveCollection;
  private firePrimitive: import("cesium").GroundPrimitive | null = null;
  private heatPrimitive: import("cesium").GroundPrimitive | null = null;
  private disposed = false;

  constructor(
    Cesium: CesiumModule,
    viewer: import("cesium").Viewer,
    sampleGround?: (lat: number, lon: number) => number,
  ) {
    this.Cesium = Cesium;
    this.viewer = viewer;
    this.sampleGround = sampleGround ?? (() => 0);
    this.windLines = new Cesium.PolylineCollection();
    this.markers = new Cesium.PointPrimitiveCollection();
    viewer.scene.primitives.add(this.windLines);
    viewer.scene.primitives.add(this.markers);
  }

  private removeGround(prim: import("cesium").GroundPrimitive | null): void {
    if (!prim) return;
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(prim);
      } catch {
        // Ignore teardown race.
      }
    }
    try {
      if (!prim.isDestroyed()) prim.destroy();
    } catch {
      // Ignore if destroyed by viewer.destroy().
    }
  }

  public update(params: {
    spread: FireSpreadResponse | null;
    heat: FireHeatResponse | null;
    exposure: FireExposureSummary | null;
    ignitions: FireIgnitionPoint[];
    toggles: FireLayerToggles;
    buildingCoords?: Map<string, { lat: number; lon: number }>;
    roadCoords?: Map<string, { lat: number; lon: number }>;
  }): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    const { spread, heat, exposure, ignitions, toggles, buildingCoords, roadCoords } = params;
    const Cesium = this.Cesium;

    this.removeGround(this.firePrimitive);
    this.removeGround(this.heatPrimitive);
    this.firePrimitive = null;
    this.heatPrimitive = null;
    this.windLines.removeAll();
    this.markers.removeAll();

    // 1. Batched relative heat exposure overlay (drawn beneath active fire cells)
    if (toggles.heatExposure && heat && heat.cells.length > 0) {
      const heatInstances: import("cesium").GeometryInstance[] = [];
      for (const c of heat.cells) {
        const alpha =
          c.category === "extreme"
            ? 0.42
            : c.category === "high"
              ? 0.34
              : c.category === "moderate"
                ? 0.25
                : 0.18;
        heatInstances.push(
          new Cesium.GeometryInstance({
            id: `fire_heat:${c.row}:${c.col}`,
            geometry: new Cesium.RectangleGeometry({
              rectangle: Cesium.Rectangle.fromDegrees(c.west, c.south, c.east, c.north),
            }),
            attributes: {
              color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                Cesium.Color.fromCssColorString(HEAT_COLORS[c.category]).withAlpha(alpha),
              ),
            },
          }),
        );
      }
      try {
        this.heatPrimitive = new Cesium.GroundPrimitive({
          geometryInstances: heatInstances,
          appearance: new Cesium.PerInstanceColorAppearance({ flat: true, translucent: true }),
          classificationType: Cesium.ClassificationType.TERRAIN,
          asynchronous: true,
        });
        this.viewer.scene.primitives.add(this.heatPrimitive);
      } catch {
        this.heatPrimitive = null;
      }
    }

    // 2. Batched fire spread cells: active fire, burned area, barriers/fuel
    if (spread && spread.cells.length > 0) {
      const fireInstances: import("cesium").GeometryInstance[] = [];
      for (const c of spread.cells) {
        let css: string | null = null;
        let alpha = 0.5;
        if (c.state === "BURNING" && toggles.activeFire) {
          css = c.is_front ? "#ef4444" : "#f97316";
          alpha = c.is_front ? 0.72 : 0.62;
        } else if (c.state === "BURNED" && toggles.burnedArea) {
          css = "#334155";
          alpha = 0.52;
        } else if (c.state === "UNBURNABLE" && toggles.fuelEligibility) {
          css = c.fuel_class === "non_fuel_water" ? "#0ea5e9" : "#94a3b8";
          alpha = 0.32;
        }
        if (!css) continue;
        fireInstances.push(
          new Cesium.GeometryInstance({
            id: `fire_cell:${c.row}:${c.col}`,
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
      if (fireInstances.length > 0) {
        try {
          this.firePrimitive = new Cesium.GroundPrimitive({
            geometryInstances: fireInstances,
            appearance: new Cesium.PerInstanceColorAppearance({ flat: true, translucent: true }),
            classificationType: Cesium.ClassificationType.TERRAIN,
            asynchronous: true,
          });
          this.viewer.scene.primitives.add(this.firePrimitive);
        } catch {
          this.firePrimitive = null;
        }
      }

      // Highlight fire-front cells cleanly as perimeter segments
      if (toggles.activeFire && spread.front_cells.length > 0) {
        for (const f of spread.front_cells.slice(0, 200)) {
          const z = this.sampleGround((f.south + f.north) * 0.5, (f.west + f.east) * 0.5) + 6;
          this.windLines.add({
            positions: Cesium.Cartesian3.fromDegreesArrayHeights([
              f.west, f.south, z,
              f.east, f.south, z,
              f.east, f.north, z,
              f.west, f.north, z,
              f.west, f.south, z,
            ]),
            width: 1.5,
            material: Cesium.Material.fromType("Color", {
              color: Cesium.Color.fromCssColorString("#b91c1c").withAlpha(0.9),
            }),
          });
        }
      }
    }

    // 3. Ignition point markers
    for (let i = 0; i < ignitions.length; i++) {
      const pt = ignitions[i];
      this.markers.add({
        id: `fire_ignition:${i}`,
        position: Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, this.sampleGround(pt.lat, pt.lon) + 28),
        pixelSize: 12,
        color: Cesium.Color.fromCssColorString("#dc2626"),
        outlineColor: Cesium.Color.fromCssColorString("#fef08a"),
        outlineWidth: 2.5,
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      });
    }

    // 4. Wind direction indicator arrow from primary ignition (shows downwind TO azimuth)
    if (toggles.windDirection && spread && ignitions.length > 0 && spread.wind_speed_kmh > 0) {
      const origin = ignitions[0];
      const rad = (spread.wind_to_deg * Math.PI) / 180;
      const lenM = Math.min(700, 180 + spread.wind_speed_kmh * 12);
      const cosLat = Math.max(0.05, Math.cos((origin.lat * Math.PI) / 180));
      const dLat = (lenM * Math.cos(rad)) / 111320;
      const dLon = (lenM * Math.sin(rad)) / (111320 * cosLat);
      const z0 = this.sampleGround(origin.lat, origin.lon) + 42;
      this.windLines.add({
        id: "fire_wind_vector",
        positions: Cesium.Cartesian3.fromDegreesArrayHeights([
          origin.lon, origin.lat, z0,
          origin.lon + dLon, origin.lat + dLat, z0,
        ]),
        width: 3.0,
        material: Cesium.Material.fromType("PolylineArrow", {
          color: Cesium.Color.fromCssColorString("#0f172a").withAlpha(0.88),
        }),
      });
    }

    // 5. Building & road exposure markers (screening proximity only)
    if (exposure) {
      if (toggles.buildingExposure && buildingCoords) {
        for (const b of exposure.buildings) {
          if (!b.exposed) continue;
          const pt = buildingCoords.get(b.building_id);
          if (!pt) continue;
          const color = b.in_fire_zone
            ? "#991b1b"
            : b.exposure_category === "extreme" || b.exposure_category === "high"
              ? "#ea580c"
              : "#d97706";
          this.markers.add({
            id: `fire_bldg:${b.building_id}`,
            position: Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, this.sampleGround(pt.lat, pt.lon) + 22),
            pixelSize: b.in_fire_zone ? 10 : 8,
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
          this.markers.add({
            id: `fire_road:${r.road_id}`,
            position: Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, this.sampleGround(pt.lat, pt.lon) + 14),
            pixelSize: 7,
            color: Cesium.Color.fromCssColorString("#b45309"),
            outlineColor: Cesium.Color.WHITE,
            outlineWidth: 1,
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          });
        }
      }
    }
  }

  public dispose(): void {
    this.disposed = true;
    this.removeGround(this.firePrimitive);
    this.removeGround(this.heatPrimitive);
    this.firePrimitive = null;
    this.heatPrimitive = null;
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.windLines);
        this.viewer.scene.primitives.remove(this.markers);
      } catch {
        // Ignore teardown race.
      }
    }
    for (const coll of [this.windLines, this.markers]) {
      try {
        if (!coll.isDestroyed()) coll.destroy();
      } catch {
        // Ignore if destroyed by viewer.destroy().
      }
    }
  }
}
