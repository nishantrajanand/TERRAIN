import type { CesiumModule } from "@/geography/layerBuilder";
import type {
  CongestionLevel,
  IntersectionSignalState,
  RoadTrafficSnapshot,
  SignalState,
  SimulationStateResponse,
  VehicleType,
} from "@/types/traffic";

const VEHICLE_DIMS: Record<VehicleType, { l: number; w: number; h: number; color: string }> = {
  car: { l: 4.5, w: 1.9, h: 1.55, color: "#2563eb" },
  motorcycle: { l: 2.3, w: 0.9, h: 1.35, color: "#0d9488" },
  bus: { l: 10.8, w: 2.55, h: 3.1, color: "#d97706" },
  truck: { l: 8.6, w: 2.45, h: 3.2, color: "#475569" },
  emergency: { l: 5.6, w: 2.15, h: 2.35, color: "#dc2626" },
};

const CONGESTION_COLORS: Record<CongestionLevel, string> = {
  free: "#16a34a",
  moderate: "#eab308",
  heavy: "#f97316",
  severe: "#dc2626",
};

const SIGNAL_COLORS: Record<SignalState, string> = {
  green: "#22c55e",
  yellow: "#eab308",
  red: "#ef4444",
};

interface VehiclePrimitiveEntry {
  type: VehicleType;
  primitive: import("cesium").Primitive;
  selected: boolean;
}

/**
 * High-performance CesiumJS 3D Traffic Renderer.
 * - Oriented 3D vehicle boxes via zero-rebuild Primitive.modelMatrix mutations
 * - Batched PolylineCollection for congestion overlays and selected route highlight
 * - Batched PointPrimitiveCollection for simulated intersection signals
 */
export class TrafficLayerController {
  private readonly Cesium: CesiumModule;
  private readonly viewer: import("cesium").Viewer;
  private readonly sampleGround: (lat: number, lon: number) => number;
  private readonly vehiclePrimitives = new Map<string, VehiclePrimitiveEntry>();
  private readonly congestionLines: import("cesium").PolylineCollection;
  private readonly routeLines: import("cesium").PolylineCollection;
  private readonly signalPoints: import("cesium").PointPrimitiveCollection;
  private readonly vehicleMarkers: import("cesium").PointPrimitiveCollection;
  private visible = true;
  private showCongestion = true;
  private showSignals = true;
  private selectedVehicleId: string | null = null;
  private disposed = false;

  constructor(
    Cesium: CesiumModule,
    viewer: import("cesium").Viewer,
    sampleGround?: (lat: number, lon: number) => number,
  ) {
    this.Cesium = Cesium;
    this.viewer = viewer;
    this.sampleGround = sampleGround ?? (() => 0);
    this.congestionLines = new Cesium.PolylineCollection();
    this.routeLines = new Cesium.PolylineCollection();
    this.signalPoints = new Cesium.PointPrimitiveCollection();
    this.vehicleMarkers = new Cesium.PointPrimitiveCollection();
    viewer.scene.primitives.add(this.congestionLines);
    viewer.scene.primitives.add(this.routeLines);
    viewer.scene.primitives.add(this.signalPoints);
    viewer.scene.primitives.add(this.vehicleMarkers);
  }

  public setOptions(opts: {
    visible?: boolean;
    showCongestion?: boolean;
    showSignals?: boolean;
    selectedVehicleId?: string | null;
  }): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    if (opts.visible !== undefined) {
      this.visible = opts.visible;
      for (const entry of this.vehiclePrimitives.values()) {
        if (!entry.primitive.isDestroyed()) entry.primitive.show = this.visible;
      }
      this.congestionLines.show = this.visible && this.showCongestion;
      this.routeLines.show = this.visible;
      this.signalPoints.show = this.visible && this.showSignals;
      this.vehicleMarkers.show = this.visible;
    }
    if (opts.showCongestion !== undefined) {
      this.showCongestion = opts.showCongestion;
      this.congestionLines.show = this.visible && this.showCongestion;
    }
    if (opts.showSignals !== undefined) {
      this.showSignals = opts.showSignals;
      this.signalPoints.show = this.visible && this.showSignals;
    }
    if (opts.selectedVehicleId !== undefined) {
      this.selectedVehicleId = opts.selectedVehicleId;
    }
  }

  private createVehiclePrimitive(
    id: string,
    vtype: VehicleType,
    isSelected: boolean,
  ): import("cesium").Primitive {
    const Cesium = this.Cesium;
    const spec = VEHICLE_DIMS[vtype] ?? VEHICLE_DIMS.car;
    // Note: in local ENU frame (+X=East, +Y=North), heading 0 aligns along +Y.
    const box = Cesium.BoxGeometry.fromDimensions({
      dimensions: new Cesium.Cartesian3(spec.w, spec.l, spec.h),
      vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT,
    });
    const colorCss = isSelected ? "#06b6d4" : spec.color;
    return new Cesium.Primitive({
      geometryInstances: new Cesium.GeometryInstance({
        id: `traffic_vehicle:${id}`,
        geometry: box,
        attributes: {
          color: Cesium.ColorGeometryInstanceAttribute.fromColor(
            Cesium.Color.fromCssColorString(colorCss).withAlpha(1.0),
          ),
        },
      }),
      appearance: new Cesium.PerInstanceColorAppearance({
        flat: false,
        translucent: false,
        closed: true,
      }),
      asynchronous: false,
      show: this.visible,
    });
  }

  private buildVehicleModelMatrix(
    lat: number,
    lon: number,
    headingDeg: number,
    vtype: VehicleType,
  ): import("cesium").Matrix4 {
    const Cesium = this.Cesium;
    const spec = VEHICLE_DIMS[vtype] ?? VEHICLE_DIMS.car;
    const groundElev = this.sampleGround(lat, lon);
    // Elevate slightly above road surface primitive (+0.6m) plus half vehicle height.
    const center = Cesium.Cartesian3.fromDegrees(lon, lat, groundElev + spec.h * 0.5 + 0.6);
    // Heading is clockwise from North in degrees; Cesium HeadingPitchRoll heading=0 faces +X (East).
    const hpr = new Cesium.HeadingPitchRoll(
      Cesium.Math.toRadians(headingDeg),
      0,
      0,
    );
    return Cesium.Transforms.headingPitchRollToFixedFrame(center, hpr);
  }

  public update(state: SimulationStateResponse | null): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    if (!state || state.vehicles.length === 0) {
      this.clearVehicles();
      this.congestionLines.removeAll();
      this.routeLines.removeAll();
      this.signalPoints.removeAll();
      this.vehicleMarkers.removeAll();
      return;
    }

    const Cesium = this.Cesium;
    const activeIds = new Set<string>();

    // 1. Update or create 3D vehicle primitives via modelMatrix mutation + overview markers.
    this.vehicleMarkers.removeAll();
    this.vehicleMarkers.show = this.visible;
    for (const v of state.vehicles) {
      activeIds.add(v.id);
      const isSelected = v.id === this.selectedVehicleId;
      const spec = VEHICLE_DIMS[v.vehicle_type] ?? VEHICLE_DIMS.car;
      const gElev = this.sampleGround(v.lat, v.lon);
      this.vehicleMarkers.add({
        id: `traffic_vehicle:${v.id}`,
        position: Cesium.Cartesian3.fromDegrees(v.lon, v.lat, gElev + spec.h + 1.4),
        pixelSize: isSelected ? 10 : v.vehicle_type === "bus" || v.vehicle_type === "truck" ? 7.5 : 6,
        color: Cesium.Color.fromCssColorString(isSelected ? "#06b6d4" : spec.color),
        outlineColor: Cesium.Color.WHITE,
        outlineWidth: isSelected ? 2 : 1,
        disableDepthTestDistance: 1600,
      });
      const existing = this.vehiclePrimitives.get(v.id);
      if (existing && (existing.type !== v.vehicle_type || existing.selected !== isSelected)) {
        try {
          this.viewer.scene.primitives.remove(existing.primitive);
          if (!existing.primitive.isDestroyed()) existing.primitive.destroy();
        } catch {
          // Ignore already removed primitive.
        }
        this.vehiclePrimitives.delete(v.id);
      }

      let entry = this.vehiclePrimitives.get(v.id);
      if (!entry) {
        const primitive = this.createVehiclePrimitive(v.id, v.vehicle_type, isSelected);
        primitive.modelMatrix = this.buildVehicleModelMatrix(
          v.lat,
          v.lon,
          v.heading_deg,
          v.vehicle_type,
        );
        this.viewer.scene.primitives.add(primitive);
        entry = { type: v.vehicle_type, primitive, selected: isSelected };
        this.vehiclePrimitives.set(v.id, entry);
      } else if (!entry.primitive.isDestroyed()) {
        entry.primitive.modelMatrix = this.buildVehicleModelMatrix(
          v.lat,
          v.lon,
          v.heading_deg,
          v.vehicle_type,
        );
        entry.primitive.show = this.visible;
      }
    }

    // Remove departed/completed vehicles cleanly.
    for (const [vid, entry] of this.vehiclePrimitives.entries()) {
      if (!activeIds.has(vid)) {
        try {
          this.viewer.scene.primitives.remove(entry.primitive);
          if (!entry.primitive.isDestroyed()) entry.primitive.destroy();
        } catch {
          // Ignore.
        }
        this.vehiclePrimitives.delete(vid);
      }
    }

    // 2. Update batched congestion road overlay lines.
    this.congestionLines.removeAll();
    this.congestionLines.show = this.visible && this.showCongestion;
    if (this.showCongestion) {
      for (const r of state.roads) {
        if (r.geometry.length < 2) continue;
        this.addRoadCongestionLine(r);
      }
    }

    // 3. Highlight selected vehicle route if available.
    this.routeLines.removeAll();
    this.routeLines.show = this.visible;
    if (this.selectedVehicleId) {
      const selV = state.vehicles.find((v) => v.id === this.selectedVehicleId);
      if (selV?.route_geometry && selV.route_geometry.length >= 2) {
        const elev = this.sampleGround(selV.lat, selV.lon) + 2.2;
        this.routeLines.add({
          id: `traffic_route:${selV.id}`,
          positions: Cesium.Cartesian3.fromDegreesArrayHeights(
            selV.route_geometry.flatMap(([lon, lat]) => [lon, lat, elev]),
          ),
          width: 4.5,
          material: Cesium.Material.fromType("Color", {
            color: Cesium.Color.fromCssColorString("#06b6d4").withAlpha(0.92),
          }),
        });
      }
    }

    // 4. Update simulated intersection signal beacons.
    this.signalPoints.removeAll();
    this.signalPoints.show = this.visible && this.showSignals;
    if (this.showSignals) {
      for (const sig of state.intersections) {
        this.addSignalPoint(sig);
      }
    }
  }

  private addRoadCongestionLine(r: RoadTrafficSnapshot): void {
    const Cesium = this.Cesium;
    const mid = r.geometry[Math.floor(r.geometry.length / 2)];
    const elev = this.sampleGround(mid[1], mid[0]) + 1.1;
    const hex = CONGESTION_COLORS[r.congestion_level] ?? "#16a34a";
    const width =
      r.congestion_level === "severe"
        ? 5.5
        : r.congestion_level === "heavy"
          ? 4.6
          : r.congestion_level === "moderate"
            ? 3.8
            : 2.8;
    this.congestionLines.add({
      id: `traffic_edge:${r.edge_id}`,
      positions: Cesium.Cartesian3.fromDegreesArrayHeights(
        r.geometry.flatMap(([lon, lat]) => [lon, lat, elev]),
      ),
      width,
      material: Cesium.Material.fromType("Color", {
        color: Cesium.Color.fromCssColorString(hex).withAlpha(
          r.congestion_level === "free" ? 0.45 : 0.85,
        ),
      }),
    });
  }

  private addSignalPoint(sig: IntersectionSignalState): void {
    const Cesium = this.Cesium;
    const elev = this.sampleGround(sig.lat, sig.lon) + 7.2;
    const hex = SIGNAL_COLORS[sig.phase_a_state] ?? "#22c55e";
    this.signalPoints.add({
      id: `traffic_signal:${sig.intersection_id}`,
      position: Cesium.Cartesian3.fromDegrees(sig.lon, sig.lat, elev),
      pixelSize: sig.queue_length > 0 ? 10 : 7,
      color: Cesium.Color.fromCssColorString(hex),
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 1.5,
      disableDepthTestDistance: 800,
    });
  }

  private clearVehicles(): void {
    for (const entry of this.vehiclePrimitives.values()) {
      try {
        if (!this.viewer.isDestroyed()) {
          this.viewer.scene.primitives.remove(entry.primitive);
        }
        if (!entry.primitive.isDestroyed()) entry.primitive.destroy();
      } catch {
        // Ignore.
      }
    }
    this.vehiclePrimitives.clear();
  }

  public dispose(): void {
    this.disposed = true;
    this.clearVehicles();
    if (!this.viewer.isDestroyed()) {
      try {
        this.viewer.scene.primitives.remove(this.congestionLines);
        this.viewer.scene.primitives.remove(this.routeLines);
        this.viewer.scene.primitives.remove(this.signalPoints);
        this.viewer.scene.primitives.remove(this.vehicleMarkers);
      } catch {
        // Ignore if already removed during viewer teardown.
      }
    }
    for (const coll of [
      this.congestionLines,
      this.routeLines,
      this.signalPoints,
      this.vehicleMarkers,
    ]) {
      try {
        if (!coll.isDestroyed()) coll.destroy();
      } catch {
        // Ignore if already destroyed by Cesium viewer.destroy().
      }
    }
  }
}
