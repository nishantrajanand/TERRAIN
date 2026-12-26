import type { CesiumModule } from "@/geography/layerBuilder";

export interface InputTelemetry {
  wheelEventsReceived: number;
  lastWheelDelta: number | null;
  lastInteraction: string;
}

export interface CameraControllerCallbacks {
  onPickClick: (x: number, y: number) => void;
  onDoubleClick: (x: number, y: number) => void;
  onCameraMoved: () => void;
  onInputTelemetry: (telemetry: InputTelemetry) => void;
}

const MIN_RANGE_M = 18;
const MAX_RANGE_M = 20_000_000;
const MIN_PITCH_RAD = (-89 * Math.PI) / 180;
const MAX_PITCH_RAD = (-8 * Math.PI) / 180;
const LOOK_MAX_PITCH_RAD = (30 * Math.PI) / 180;
const MOVE_KEYS = ["KeyW", "KeyA", "KeyS", "KeyD", "KeyQ", "KeyE"];
const CLICK_THRESHOLD_PX = 5;

/**
 * Single free-camera controller. The Cesium camera is the only source of truth (no stored pivot).
 * Left drag pans, right drag orbits the point at screen centre, middle drag looks around,
 * wheel zooms to the cursor, W/A/S/D move along the heading, Q/E move down/up.
 */
export class MirrorCameraController {
  private readonly Cesium: CesiumModule;
  private readonly viewer: import("cesium").Viewer;
  private readonly canvas: HTMLCanvasElement;
  private readonly callbacks: CameraControllerCallbacks;

  private activeButton: number | null = null;
  private downX = 0;
  private downY = 0;
  private lastX = 0;
  private lastY = 0;
  private dragged = false;
  private orbitPoint: import("cesium").Cartesian3 | null = null;

  private pointers = new Map<number, { x: number; y: number }>();
  private lastPinchDist: number | null = null;

  private keys = new Set<string>();
  private velocity = { forward: 0, right: 0, up: 0 };
  private pendingZoom = 0;
  private zoomAnchor: import("cesium").Cartesian3 | null = null;
  private frame: number | null = null;
  private lastTime = 0;

  private wheelEventsReceived = 0;
  private lastWheelDelta: number | null = null;
  private lastInteraction = "none";

  private moveEndTimer: number | null = null;
  private disposed = false;

  constructor(Cesium: CesiumModule, viewer: import("cesium").Viewer, callbacks: CameraControllerCallbacks) {
    this.Cesium = Cesium;
    this.viewer = viewer;
    this.canvas = viewer.scene.canvas;
    this.callbacks = callbacks;

    const ctrl = viewer.scene.screenSpaceCameraController;
    ctrl.enableZoom = false;
    ctrl.enableRotate = false;
    ctrl.enableTilt = false;
    ctrl.enableTranslate = false;
    ctrl.enableLook = false;

    this.canvas.style.touchAction = "none";
    this.canvas.style.cursor = "grab";
    this.bindEvents();
  }

  public getState() {
    const { Cesium, viewer } = this;
    const camera = viewer.camera;
    const target = this.centerPoint();
    const carto = target ? Cesium.Cartographic.fromCartesian(target) : camera.positionCartographic;
    return {
      pivotLat: Cesium.Math.toDegrees(carto.latitude),
      pivotLon: Cesium.Math.toDegrees(carto.longitude),
      headingDeg: (Cesium.Math.toDegrees(camera.heading) + 360) % 360,
      pitchDeg: Cesium.Math.toDegrees(camera.pitch),
      rangeM: target ? Cesium.Cartesian3.distance(camera.positionWC, target) : camera.positionCartographic.height,
    };
  }

  public getTelemetry(): InputTelemetry {
    return {
      wheelEventsReceived: this.wheelEventsReceived,
      lastWheelDelta: this.lastWheelDelta,
      lastInteraction: this.lastInteraction,
    };
  }

  public applyImmediate(): void {
    this.scheduleMoveNotify();
  }

  public setTargetInstant(lat: number, lon: number, headingDeg: number, pitchDeg: number, rangeM: number, heightOffsetM = 6): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    this.stop();
    const { Cesium } = this;
    this.orbit(
      Cesium.Cartesian3.fromDegrees(lon, lat, heightOffsetM),
      Cesium.Math.toRadians(headingDeg),
      this.clampPitch(Cesium.Math.toRadians(pitchDeg), MAX_PITCH_RAD),
      Math.max(MIN_RANGE_M, Math.min(MAX_RANGE_M, rangeM)),
    );
  }

  public flyToTarget(lat: number, lon: number, headingDeg: number, pitchDeg: number, rangeM: number, heightOffsetM = 6, duration = 0.9): void {
    if (this.disposed || this.viewer.isDestroyed()) return;
    this.stop();
    const { Cesium, viewer } = this;
    const sphere = new Cesium.BoundingSphere(Cesium.Cartesian3.fromDegrees(lon, lat, heightOffsetM), 25);
    viewer.camera.flyToBoundingSphere(sphere, {
      offset: new Cesium.HeadingPitchRange(
        Cesium.Math.toRadians(headingDeg),
        this.clampPitch(Cesium.Math.toRadians(pitchDeg), MAX_PITCH_RAD),
        Math.max(MIN_RANGE_M, Math.min(MAX_RANGE_M, rangeM)),
      ),
      duration,
      complete: () => {
        if (!this.disposed && !viewer.isDestroyed()) this.scheduleMoveNotify();
      },
    });
  }

  public zoomByFactor(factor: number, reason = "button_zoom"): void {
    this.viewer.camera.cancelFlight();
    this.zoomAnchor = this.centerPoint();
    this.pendingZoom += Math.log(factor);
    this.lastInteraction = reason;
    this.emitTelemetry();
    this.wake();
  }

  public resetNorth(): void {
    this.rotateAroundCenter(0, this.viewer.camera.pitch, "reset_north");
  }

  public resetOrientation(): void {
    this.rotateAroundCenter(0, this.Cesium.Math.toRadians(-45), "reset_orientation");
  }

  public tiltBy(deg: number): void {
    const camera = this.viewer.camera;
    const pitch = this.clampPitch(camera.pitch + this.Cesium.Math.toRadians(deg), MAX_PITCH_RAD);
    this.rotateAroundCenter(camera.heading, pitch, "button_tilt");
  }

  private rotateAroundCenter(heading: number, pitch: number, reason: string): void {
    this.stop();
    const target = this.centerPoint();
    if (target) {
      const range = this.Cesium.Cartesian3.distance(this.viewer.camera.positionWC, target);
      this.orbit(target, heading, pitch, range);
    } else {
      this.viewer.camera.setView({ orientation: { heading, pitch, roll: 0 } });
      this.scheduleMoveNotify();
    }
    this.lastInteraction = reason;
    this.emitTelemetry();
  }

  private clampPitch(pitch: number, max = LOOK_MAX_PITCH_RAD): number {
    return Math.max(MIN_PITCH_RAD, Math.min(max, pitch));
  }

  private orbit(target: import("cesium").Cartesian3, heading: number, pitch: number, range: number): void {
    const { Cesium, viewer } = this;
    viewer.camera.lookAt(target, new Cesium.HeadingPitchRange(heading, pitch, range));
    viewer.camera.lookAtTransform(Cesium.Matrix4.IDENTITY);
    this.scheduleMoveNotify();
  }

  private pointAt(x: number, y: number): import("cesium").Cartesian3 | null {
    const { Cesium, viewer } = this;
    const pos = new Cesium.Cartesian2(x, y);
    if (viewer.scene.pickPositionSupported) {
      const hit = viewer.scene.pickPosition(pos);
      if (hit) return hit;
    }
    return viewer.camera.pickEllipsoid(pos, viewer.scene.globe.ellipsoid) ?? null;
  }

  private centerPoint() {
    return this.pointAt(this.canvas.clientWidth / 2, this.canvas.clientHeight / 2);
  }

  /** Moves the camera, keeping it above terrain and out of rendered buildings where detectable. */
  private place(lon: number, lat: number, height: number): void {
    const { Cesium, viewer } = this;
    const scene = viewer.scene;
    const here = viewer.camera.positionCartographic;
    const next = new Cesium.Cartographic(lon, lat, height);
    const ground = scene.globe.show ? (scene.globe.getHeight(next) ?? 0) : 0;

    // Only sample near the ground: sampleHeight costs a render pass.
    if (height - ground < 300 && scene.sampleHeightSupported) {
      const top = scene.sampleHeight(next);
      const topHere = scene.sampleHeight(here);
      const insideAlready = topHere !== undefined && topHere > here.height;
      if (top !== undefined && top + 2 > height && !insideAlready) {
        next.longitude = here.longitude;
        next.latitude = here.latitude;
        next.height = Math.max(here.height, height);
        this.velocity.forward = this.velocity.right = 0;
      }
    }
    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromRadians(
        next.longitude,
        next.latitude,
        Math.max(ground + 2, Math.min(MAX_RANGE_M, next.height)),
      ),
      orientation: { heading: viewer.camera.heading, pitch: viewer.camera.pitch, roll: 0 },
    });
    this.scheduleMoveNotify();
  }

  private moveMeters(forward: number, right: number, up: number): void {
    const camera = this.viewer.camera;
    const carto = camera.positionCartographic;
    const sin = Math.sin(camera.heading);
    const cos = Math.cos(camera.heading);
    const north = forward * cos - right * sin;
    const east = forward * sin + right * cos;
    const radius = 6_371_000;
    const lat = Math.max(-1.55, Math.min(1.55, carto.latitude + north / radius));
    const lon = carto.longitude + east / (radius * Math.max(0.05, Math.cos(carto.latitude)));
    this.place(lon, lat, carto.height + up);
  }

  private zoomStep(logStep: number): void {
    const { Cesium, viewer } = this;
    const camera = viewer.camera;
    const factor = Math.exp(logStep);
    const anchor = this.zoomAnchor;
    let next: import("cesium").Cartesian3;
    if (anchor) {
      const offset = Cesium.Cartesian3.subtract(camera.positionWC, anchor, new Cesium.Cartesian3());
      const distance = Cesium.Cartesian3.magnitude(offset);
      if (distance * factor < MIN_RANGE_M && factor < 1) {
        this.pendingZoom = 0;
        return;
      }
      next = Cesium.Cartesian3.add(anchor, Cesium.Cartesian3.multiplyByScalar(offset, factor, offset), offset);
    } else {
      const step = Math.max(MIN_RANGE_M, camera.positionCartographic.height) * (1 - factor);
      next = Cesium.Cartesian3.add(
        camera.positionWC,
        Cesium.Cartesian3.multiplyByScalar(camera.directionWC, step, new Cesium.Cartesian3()),
        new Cesium.Cartesian3(),
      );
    }
    const carto = Cesium.Cartographic.fromCartesian(next);
    this.place(carto.longitude, carto.latitude, carto.height);
  }

  private stop(): void {
    this.keys.clear();
    this.velocity = { forward: 0, right: 0, up: 0 };
    this.pendingZoom = 0;
    if (!this.viewer.isDestroyed()) this.viewer.camera.cancelFlight();
  }

  private wake(): void {
    if (this.frame !== null || this.disposed) return;
    this.lastTime = performance.now();
    this.frame = window.requestAnimationFrame(this.tick);
  }

  private readonly tick = (time: number): void => {
    this.frame = null;
    if (this.disposed || this.viewer.isDestroyed()) return;
    const dt = Math.max(0, Math.min(0.05, (time - this.lastTime) / 1000));
    this.lastTime = time;

    const key = (code: string) => (this.keys.has(code) ? 1 : 0);
    const height = Math.max(10, this.viewer.camera.positionCartographic.height);
    const speed = height * (this.keys.has("Shift") ? 2.4 : 0.8);
    const ease = 1 - Math.exp(-dt * 8);
    const v = this.velocity;
    v.forward += ((key("KeyW") - key("KeyS")) * speed - v.forward) * ease;
    v.right += ((key("KeyD") - key("KeyA")) * speed - v.right) * ease;
    v.up += ((key("KeyE") - key("KeyQ")) * speed - v.up) * ease;

    const moving = Math.abs(v.forward) + Math.abs(v.right) + Math.abs(v.up) > 0.3;
    if (moving) this.moveMeters(v.forward * dt, v.right * dt, v.up * dt);

    if (Math.abs(this.pendingZoom) > 0.002) {
      const step = this.pendingZoom * (1 - Math.exp(-dt * 12));
      this.pendingZoom -= step;
      this.zoomStep(step);
    } else {
      this.pendingZoom = 0;
    }

    if (moving || this.pendingZoom !== 0 || MOVE_KEYS.some((k) => this.keys.has(k))) {
      this.frame = window.requestAnimationFrame(this.tick);
    }
  };

  private readonly onKeyDown = (event: KeyboardEvent): void => {
    const el = event.target as HTMLElement | null;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (el?.closest?.("input, textarea, select, [contenteditable='true']")) return;
    if (event.code === "Escape" || (event.code === "Space" && !el?.closest?.("button"))) {
      if (event.code === "Space") event.preventDefault();
      this.stop();
      return;
    }
    if (event.key === "Shift") this.keys.add("Shift");
    if (MOVE_KEYS.includes(event.code)) {
      event.preventDefault();
      this.viewer.camera.cancelFlight();
      this.keys.add(event.code);
      this.lastInteraction = "keyboard_move";
      this.wake();
    }
  };

  private readonly onKeyUp = (event: KeyboardEvent): void => {
    this.keys.delete(event.key === "Shift" ? "Shift" : event.code);
  };

  private readonly onBlur = (): void => {
    this.keys.clear();
  };

  private scheduleMoveNotify(): void {
    if (this.moveEndTimer !== null) {
      window.clearTimeout(this.moveEndTimer);
    }
    this.moveEndTimer = window.setTimeout(() => {
      this.moveEndTimer = null;
      if (!this.disposed) this.callbacks.onCameraMoved();
    }, 150);
  }

  private emitTelemetry(): void {
    this.callbacks.onInputTelemetry(this.getTelemetry());
  }

  private readonly onWheel = (event: WheelEvent): void => {
    if (this.disposed || this.viewer.isDestroyed()) return;
    event.preventDefault();
    event.stopPropagation();

    // Normalize line/page wheel modes into consistent pixel-like deltas.
    let delta = event.deltaY;
    if (event.deltaMode === 1) delta *= 32;
    else if (event.deltaMode === 2) delta *= 400;
    if (!Number.isFinite(delta) || delta === 0) return;

    const rect = this.canvas.getBoundingClientRect();
    this.viewer.camera.cancelFlight();
    if (this.pendingZoom === 0) this.zoomAnchor = this.pointAt(event.clientX - rect.left, event.clientY - rect.top);
    this.pendingZoom += Math.max(-400, Math.min(400, delta)) * 0.0022;

    this.wheelEventsReceived += 1;
    this.lastWheelDelta = Math.round(delta);
    this.lastInteraction = delta < 0 ? "wheel_zoom_in" : "wheel_zoom_out";
    this.emitTelemetry();
    this.wake();
  };

  private readonly onPointerDown = (event: PointerEvent): void => {
    if (this.disposed || this.viewer.isDestroyed()) return;
    this.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });

    if (this.pointers.size === 2) {
      const pts = Array.from(this.pointers.values());
      this.lastPinchDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      this.activeButton = null;
      return;
    }

    if (event.button === 0 || event.button === 1 || event.button === 2) {
      this.activeButton = event.button;
      this.downX = event.clientX;
      this.downY = event.clientY;
      this.lastX = event.clientX;
      this.lastY = event.clientY;
      this.dragged = false;
      this.viewer.camera.cancelFlight();
      this.orbitPoint = event.button === 2 ? this.centerPoint() : null;
      this.canvas.style.cursor = "grabbing";
      try {
        this.canvas.setPointerCapture(event.pointerId);
      } catch {
        // Synthetic events (e.g. automated CDP dispatch) may not support pointer capture.
      }
      if (event.button === 1) {
        event.preventDefault();
      }
    }
  };

  private readonly onPointerMove = (event: PointerEvent): void => {
    if (this.disposed || this.viewer.isDestroyed()) return;

    if (this.pointers.has(event.pointerId)) {
      this.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    }

    // Two-finger touch pinch zoom.
    if (this.pointers.size === 2 && this.lastPinchDist !== null) {
      const pts = Array.from(this.pointers.values());
      const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
      if (dist > 5 && this.lastPinchDist > 5) {
        const ratio = this.lastPinchDist / dist;
        this.zoomAnchor = this.centerPoint();
        this.pendingZoom += Math.log(ratio);
        this.lastInteraction = "pinch_zoom";
        this.emitTelemetry();
        this.wake();
      }
      this.lastPinchDist = dist;
      return;
    }

    if (this.activeButton === null) return;

    const dx = event.clientX - this.lastX;
    const dy = event.clientY - this.lastY;
    this.lastX = event.clientX;
    this.lastY = event.clientY;

    if (
      Math.abs(event.clientX - this.downX) >= CLICK_THRESHOLD_PX ||
      Math.abs(event.clientY - this.downY) >= CLICK_THRESHOLD_PX
    ) {
      this.dragged = true;
    }

    if (!this.dragged) return;
    const camera = this.viewer.camera;

    if (this.activeButton === 0) {
      const pitchFactor = Math.max(0.25, Math.abs(Math.sin(camera.pitch)));
      const distance = Math.max(MIN_RANGE_M, camera.positionCartographic.height) / pitchFactor;
      const metersPerPixel = (1.15 * distance) / Math.max(1, this.canvas.clientHeight);
      this.moveMeters((dy * metersPerPixel) / pitchFactor, -dx * metersPerPixel, 0);
      this.lastInteraction = "left_drag_pan";
    } else if (this.activeButton === 2 && this.orbitPoint) {
      const range = this.Cesium.Cartesian3.distance(camera.positionWC, this.orbitPoint);
      this.orbit(this.orbitPoint, camera.heading + dx * 0.005, this.clampPitch(camera.pitch - dy * 0.004, MAX_PITCH_RAD), range);
      this.lastInteraction = "right_drag_orbit";
    } else {
      camera.setView({
        orientation: { heading: camera.heading + dx * 0.004, pitch: this.clampPitch(camera.pitch - dy * 0.003), roll: 0 },
      });
      this.scheduleMoveNotify();
      this.lastInteraction = "middle_drag_look";
    }
    this.emitTelemetry();
  };

  private readonly onPointerUp = (event: PointerEvent): void => {
    this.pointers.delete(event.pointerId);
    if (this.pointers.size < 2) {
      this.lastPinchDist = null;
    }

    if (this.activeButton === null) return;
    const wasButton = this.activeButton;
    const wasDragged = this.dragged;
    this.activeButton = null;
    this.canvas.style.cursor = "grab";

    try {
      this.canvas.releasePointerCapture(event.pointerId);
    } catch {
      // Ignore if not captured.
    }

    if (wasButton === 0 && !wasDragged) {
      const rect = this.canvas.getBoundingClientRect();
      this.lastInteraction = "left_click_pick";
      this.emitTelemetry();
      this.callbacks.onPickClick(
        event.clientX - rect.left,
        event.clientY - rect.top,
      );
    }
  };

  private readonly onDoubleClick = (event: MouseEvent): void => {
    if (this.disposed || this.viewer.isDestroyed()) return;
    const rect = this.canvas.getBoundingClientRect();
    this.lastInteraction = "double_click_focus";
    this.emitTelemetry();
    this.callbacks.onDoubleClick(
      event.clientX - rect.left,
      event.clientY - rect.top,
    );
  };

  private readonly onContextMenu = (event: MouseEvent): void => {
    // Prevent native right-click menu ONLY over the Cesium canvas so right-drag tilt is smooth.
    event.preventDefault();
  };

  private bindEvents(): void {
    this.canvas.addEventListener("wheel", this.onWheel, { passive: false });
    this.canvas.addEventListener("pointerdown", this.onPointerDown);
    window.addEventListener("pointermove", this.onPointerMove);
    window.addEventListener("pointerup", this.onPointerUp);
    window.addEventListener("pointercancel", this.onPointerUp);
    window.addEventListener("keydown", this.onKeyDown);
    window.addEventListener("keyup", this.onKeyUp);
    window.addEventListener("blur", this.onBlur);
    this.canvas.addEventListener("dblclick", this.onDoubleClick);
    this.canvas.addEventListener("contextmenu", this.onContextMenu);
  }

  public dispose(): void {
    this.disposed = true;
    if (this.frame !== null) window.cancelAnimationFrame(this.frame);
    window.removeEventListener("pointercancel", this.onPointerUp);
    window.removeEventListener("keydown", this.onKeyDown);
    window.removeEventListener("keyup", this.onKeyUp);
    window.removeEventListener("blur", this.onBlur);
    if (this.moveEndTimer !== null) {
      window.clearTimeout(this.moveEndTimer);
      this.moveEndTimer = null;
    }
    this.canvas.removeEventListener("wheel", this.onWheel);
    this.canvas.removeEventListener("pointerdown", this.onPointerDown);
    window.removeEventListener("pointermove", this.onPointerMove);
    window.removeEventListener("pointerup", this.onPointerUp);
    this.canvas.removeEventListener("dblclick", this.onDoubleClick);
    this.canvas.removeEventListener("contextmenu", this.onContextMenu);
  }
}
