import type { CesiumModule } from "@/geography/layerBuilder";
import type {
  EarthquakeBuildingsResponse,
  EarthquakeInfrastructureResponse,
  EarthquakeLayerToggles,
  EarthquakeShakingResponse,
  ShakingCategory,
} from "@/types/earthquake";

const SHAKE_COLORS: Record<ShakingCategory, string> = {
  none: "#e2e8f0",
  low: "#fde68a",
  moderate: "#fdba74",
  high: "#f97316",
  very_high: "#b91c1c",
};

function circlePositions(
  Cesium: CesiumModule,
  lat: number,
  lon: number,
  radiusKm: number,
  heightM: number,
  segments = 64,
): import("cesium").Cartesian3[] {
  const cosLat = Math.max(0.05, Math.cos((lat * Math.PI) / 180));
  const degLat = radiusKm / 111.32;
  const degLon = radiusKm / (111.32 * cosLat);
  const coords: number[] = [];
  for (let i = 0; i <= segments; i++) {
    const a = (i / segments) * Math.PI * 2;
    coords.push(lon + Math.cos(a) * degLon, lat + Math.sin(a) * degLat, heightM);
  }
  return Cesium.Cartesian3.fromDegreesArrayHeights(coords);
}

/**
 * Dedicated Step 6.4 CesiumJS earthquake screening visualization controller.
 * Renders batched shaking heatmap cells, concentric distance rings, epicentre marker,
 * optional uniform screening sweep ring, and building/infrastructure exposure points.
 * Safe `.isDestroyed()` cleanup on dispose, reset, or city switch.
 */
export class EarthquakeLayerController {
  private readonly Cesium: CesiumModule;
  private readonly viewer: import("cesium").Viewer;
  private readonly sampleGround: (lat: number, lon: number) => number;
  private readonly ringLines: import("cesium").PolylineCollection;
  private readonly markers: import("cesium").PointPrimitiveCollection;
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
    this.ringLines = new Cesium.PolylineCollection();
    this.markers = new Cesium.PointPrimitiveCollection();
    viewer.scene.primitives.add(this.ringLines);
    viewer.scene.primitives.add(this.markers);
  }

  private clearHeat(): void {
    if (!this.heatPrimitive) return;
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.heatPrimitive);
      } catch {
        // Ignore teardown race.
      }
    }
    try {
      if (!this.heatPrimitive.isDestroyed()) this.heatPrimitive.destroy();
    } catch {
      // Ignore if destroyed by viewer.destroy().
    }
    this.heatPrimitive = null;
  }

  public update(params: {
    shaking: EarthquakeShakingResponse | null;
    buildings: EarthquakeBuildingsResponse | null;
    infrastructure: EarthquakeInfrastructureResponse | null;
    toggles: EarthquakeLayerToggles;
    buildingCoords?: Map<string, { lat: number; lon: number }>;
    infraCoords?: Map<string, { lat: number; lon: number }>;
  }): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    const { shaking, buildings, infrastructure, toggles, buildingCoords, infraCoords } = params;
    const Cesium = this.Cesium;

    this.clearHeat();
    this.ringLines.removeAll();
    this.markers.removeAll();

    if (!shaking) return;

    const baseElev = this.sampleGround(shaking.epicentre_lat, shaking.epicentre_lon);

    // 1. Batched relative shaking index heatmap (0–100, NOT MMI/PGA)
    if (toggles.heatmap && shaking.cells.length > 0) {
      const instances: import("cesium").GeometryInstance[] = [];
      for (const c of shaking.cells) {
        const alpha =
          c.category === "very_high"
            ? 0.40
            : c.category === "high"
              ? 0.30
              : c.category === "moderate"
                ? 0.22
                : 0.14;
        instances.push(
          new Cesium.GeometryInstance({
            id: `eq_cell:${c.row}:${c.col}`,
            geometry: new Cesium.RectangleGeometry({
              rectangle: Cesium.Rectangle.fromDegrees(c.west, c.south, c.east, c.north),
            }),
            attributes: {
              color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                Cesium.Color.fromCssColorString(SHAKE_COLORS[c.category]).withAlpha(
                  c.wave_reached ? alpha : alpha * 0.45,
                ),
              ),
            },
          }),
        );
      }
      try {
        this.heatPrimitive = new Cesium.GroundPrimitive({
          geometryInstances: instances,
          appearance: new Cesium.PerInstanceColorAppearance({ flat: true, translucent: true }),
          classificationType: Cesium.ClassificationType.TERRAIN,
          asynchronous: true,
        });
        this.viewer.scene.primitives.add(this.heatPrimitive);
      } catch {
        this.heatPrimitive = null;
      }
    }

    // 2. Concentric epicentral distance rings
    if (toggles.rings && shaking.rings.length > 0) {
      for (const r of shaking.rings) {
        this.ringLines.add({
          id: `eq_ring:${r.radius_km}`,
          positions: circlePositions(Cesium, r.epicentre_lat, r.epicentre_lon, r.radius_km, baseElev + 28),
          width: 1.6,
          material: Cesium.Material.fromType("PolylineDash", {
            color: Cesium.Color.fromCssColorString("#92400e").withAlpha(0.75),
            dashLength: 14,
          }),
        });
      }
    }

    // 3. Optional illustrative uniform screening sweep ring (NOT real seismic wave physics)
    if (toggles.sweepWave && shaking.wave_sweep_radius_km > 0.01) {
      this.ringLines.add({
        id: "eq_sweep_ring",
        positions: circlePositions(
          Cesium,
          shaking.epicentre_lat,
          shaking.epicentre_lon,
          shaking.wave_sweep_radius_km,
          baseElev + 38,
        ),
        width: 3.0,
        material: Cesium.Material.fromType("Color", {
          color: Cesium.Color.fromCssColorString("#b45309").withAlpha(0.92),
        }),
      });
    }

    // 4. Epicentre marker
    if (toggles.epicentre) {
      this.markers.add({
        id: "eq_epicentre",
        position: Cesium.Cartesian3.fromDegrees(shaking.epicentre_lon, shaking.epicentre_lat, baseElev + 44),
        pixelSize: 14,
        color: Cesium.Color.fromCssColorString("#b91c1c"),
        outlineColor: Cesium.Color.fromCssColorString("#fef08a"),
        outlineWidth: 2.5,
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      });
    }

    // 5. Exposed building indicators (capped cleanly by backend items list)
    if (toggles.buildings && buildings && buildingCoords) {
      for (const b of buildings.items) {
        if (b.shaking_category === "none") continue;
        const pt = buildingCoords.get(b.building_id);
        if (!pt) continue;
        const color =
          b.vulnerability_indicator === "INSUFFICIENT_DATA" || b.vulnerability_indicator === "UNKNOWN"
            ? "#64748b"
            : SHAKE_COLORS[b.shaking_category];
        this.markers.add({
          id: `eq_bldg:${b.building_id}`,
          position: Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, this.sampleGround(pt.lat, pt.lon) + 20),
          pixelSize: 8,
          color: Cesium.Color.fromCssColorString(color),
          outlineColor: Cesium.Color.WHITE,
          outlineWidth: 1.2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        });
      }
    }

    // 6. Exposed infrastructure markers
    if (toggles.infrastructure && infrastructure && infraCoords) {
      for (const inf of infrastructure.items) {
        if (inf.shaking_category === "none") continue;
        const pt = infraCoords.get(inf.infra_id);
        if (!pt) continue;
        this.markers.add({
          id: `eq_infra:${inf.infra_id}`,
          position: Cesium.Cartesian3.fromDegrees(pt.lon, pt.lat, this.sampleGround(pt.lat, pt.lon) + 14),
          pixelSize: 7,
          color: Cesium.Color.fromCssColorString("#1d4ed8"),
          outlineColor: Cesium.Color.WHITE,
          outlineWidth: 1,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        });
      }
    }
  }

  public dispose(): void {
    this.disposed = true;
    this.clearHeat();
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.ringLines);
        this.viewer.scene.primitives.remove(this.markers);
      } catch {
        // Ignore.
      }
    }
    for (const coll of [this.ringLines, this.markers]) {
      try {
        if (!coll.isDestroyed()) coll.destroy();
      } catch {
        // Ignore if destroyed by viewer.destroy().
      }
    }
  }
}
