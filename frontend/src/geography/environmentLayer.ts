import type { CesiumModule } from "@/geography/layerBuilder";
import type {
  EnvironmentAnalyticsResponse,
  EnvironmentLayerToggles,
  HeatGridCell,
} from "@/types/environment";

function tempToColorCss(tempC: number | null): string {
  if (tempC === null) return "#94a3b8";
  if (tempC <= 5) return "#2563eb";
  if (tempC <= 15) return "#0891b2";
  if (tempC <= 22) return "#16a34a";
  if (tempC <= 28) return "#eab308";
  if (tempC <= 34) return "#f97316";
  return "#dc2626";
}

function pm25ToColorCss(pm25: number | null): string {
  if (pm25 === null) return "#64748b";
  if (pm25 <= 12) return "#16a34a";
  if (pm25 <= 35.4) return "#eab308";
  if (pm25 <= 55.4) return "#f97316";
  if (pm25 <= 150.4) return "#dc2626";
  return "#7e22ce";
}

/**
 * CesiumJS Environmental Intelligence Layer.
 * - Air-quality / sensor station markers (clickable)
 * - Modelled 3x3 heat grid cells (ESTIMATED, translucent)
 * - Wind direction/speed vector lines
 * - Rainfall markers (only where precipitation > 0)
 * Zero interference with buildings, roads, or Step 4 traffic layers.
 */
export class EnvironmentLayerController {
  private readonly Cesium: CesiumModule;
  private readonly viewer: import("cesium").Viewer;
  private readonly sampleGround: (lat: number, lon: number) => number;
  private readonly stationPoints: import("cesium").PointPrimitiveCollection;
  private readonly rainPoints: import("cesium").PointPrimitiveCollection;
  private readonly windLines: import("cesium").PolylineCollection;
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
    this.stationPoints = new Cesium.PointPrimitiveCollection();
    this.rainPoints = new Cesium.PointPrimitiveCollection();
    this.windLines = new Cesium.PolylineCollection();
    viewer.scene.primitives.add(this.stationPoints);
    viewer.scene.primitives.add(this.rainPoints);
    viewer.scene.primitives.add(this.windLines);
  }

  private clearHeat(): void {
    if (!this.heatPrimitive) return;
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.heatPrimitive);
      } catch {
        // Ignore if removed during teardown.
      }
    }
    try {
      if (!this.heatPrimitive.isDestroyed()) this.heatPrimitive.destroy();
    } catch {
      // Ignore if destroyed by viewer.destroy().
    }
    this.heatPrimitive = null;
  }

  public update(
    data: EnvironmentAnalyticsResponse | null,
    toggles: EnvironmentLayerToggles,
    selectedStationId: string | null,
  ): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    this.stationPoints.removeAll();
    this.rainPoints.removeAll();
    this.windLines.removeAll();
    this.clearHeat();

    if (!data) return;
    const Cesium = this.Cesium;

    // 1. Air-quality & noise station markers (never invents fake stations).
    if (toggles.stations) {
      for (const st of data.air_quality.stations) {
        const elev = this.sampleGround(st.lat, st.lon) + 28;
        const isSel = st.id === selectedStationId;
        // Model grid points (NOT physical stations) vs real physical station markers.
        const isPhysical = st.station_type === "air_quality_station";
        const colorCss = isSel
          ? "#06b6d4"
          : isPhysical
            ? pm25ToColorCss(st.primary_value)
            : "#f59e0b";
        this.stationPoints.add({
          id: `env_station:${st.id}`,
          position: Cesium.Cartesian3.fromDegrees(st.lon, st.lat, elev),
          pixelSize: isSel ? 16 : isPhysical ? 13 : 11,
          color: Cesium.Color.fromCssColorString(colorCss),
          outlineColor: isPhysical ? Cesium.Color.fromCssColorString("#0f172a") : Cesium.Color.WHITE,
          outlineWidth: isPhysical ? 2.5 : 2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        });
      }
    }
    if (toggles.noiseStations && data.noise.available) {
      for (const st of data.noise.stations) {
        const elev = this.sampleGround(st.lat, st.lon) + 28;
        this.stationPoints.add({
          id: `env_station:${st.id}`,
          position: Cesium.Cartesian3.fromDegrees(st.lon, st.lat, elev),
          pixelSize: 11,
          color: Cesium.Color.fromCssColorString("#7c3aed"),
          outlineColor: Cesium.Color.WHITE,
          outlineWidth: 2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        });
      }
    }

    // 2. Estimated 3x3 urban heat grid cells (explicitly regional model resolution).
    const cells: HeatGridCell[] = data.temperature.grid_cells ?? [];
    if (toggles.heatGrid && cells.length > 0) {
      const instances: import("cesium").GeometryInstance[] = [];
      for (const c of cells) {
        const h = c.half_size_deg;
        instances.push(
          new Cesium.GeometryInstance({
            id: `env_heat:${c.id}`,
            geometry: new Cesium.RectangleGeometry({
              rectangle: Cesium.Rectangle.fromDegrees(
                c.lon - h,
                c.lat - h,
                c.lon + h,
                c.lat + h,
              ),
            }),
            attributes: {
              color: Cesium.ColorGeometryInstanceAttribute.fromColor(
                Cesium.Color.fromCssColorString(tempToColorCss(c.air_temp_c)).withAlpha(0.18),
              ),
            },
          }),
        );
      }
      try {
        this.heatPrimitive = new Cesium.GroundPrimitive({
          geometryInstances: instances,
          appearance: new Cesium.PerInstanceColorAppearance({
            flat: true,
            translucent: true,
          }),
          classificationType: Cesium.ClassificationType.TERRAIN,
          asynchronous: true,
        });
        this.viewer.scene.primitives.add(this.heatPrimitive);
      } catch {
        this.heatPrimitive = null;
      }
    }

    // 3. Wind direction & speed vector arrows from real Open-Meteo grid points.
    if (toggles.windVectors && cells.length > 0) {
      for (const c of cells) {
        if (c.wind_speed_kph === null || c.wind_direction_deg === null) continue;
        // Meteorological wind direction is "from"; arrow points downwind (+180°).
        const rad = ((c.wind_direction_deg + 180) * Math.PI) / 180;
        const lenDeg = Math.min(0.018, 0.004 + c.wind_speed_kph * 0.00045);
        const endLon = c.lon + Math.sin(rad) * lenDeg;
        const endLat = c.lat + Math.cos(rad) * lenDeg;
        const elev = this.sampleGround(c.lat, c.lon) + 125;
        this.windLines.add({
          id: `env_wind:${c.id}`,
          positions: Cesium.Cartesian3.fromDegreesArrayHeights([
            c.lon, c.lat, elev,
            endLon, endLat, elev,
          ]),
          width: 2.5,
          material: Cesium.Material.fromType("Color", {
            color: Cesium.Color.fromCssColorString("#0284c7").withAlpha(0.88),
          }),
        });
      }
    }

    // 4. Rainfall markers (only rendered where precipitation > 0 mm).
    if (toggles.rainfall && cells.length > 0) {
      for (const c of cells) {
        if (c.precipitation_mm === null || c.precipitation_mm <= 0) continue;
        const elev = this.sampleGround(c.lat, c.lon) + 60;
        this.rainPoints.add({
          id: `env_rain:${c.id}`,
          position: Cesium.Cartesian3.fromDegrees(c.lon, c.lat, elev),
          pixelSize: Math.min(20, 8 + c.precipitation_mm * 3),
          color: Cesium.Color.fromCssColorString("#0ea5e9").withAlpha(0.82),
          outlineColor: Cesium.Color.WHITE,
          outlineWidth: 1.5,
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
        this.viewer.scene.primitives.remove(this.stationPoints);
        this.viewer.scene.primitives.remove(this.rainPoints);
        this.viewer.scene.primitives.remove(this.windLines);
      } catch {
        // Ignore.
      }
    }
    for (const coll of [this.stationPoints, this.rainPoints, this.windLines]) {
      try {
        if (!coll.isDestroyed()) coll.destroy();
      } catch {
        // Ignore if destroyed by viewer.destroy().
      }
    }
  }
}
