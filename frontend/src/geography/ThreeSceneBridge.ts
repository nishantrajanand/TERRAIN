import * as THREE from "three";

/**
 * Isolated Three.js rendering bridge prepared for future custom 3D objects,
 * simulation overlays, and visual effects.
 *
 * Architectural rule:
 * - Custom Three.js rendering remains strictly separate from CesiumJS
 *   geographical rendering.
 * - Step 0 mounts zero fabricated buildings, vehicles, or city meshes.
 */
export class ThreeSceneBridge {
  public readonly scene: THREE.Scene;
  public readonly camera: THREE.PerspectiveCamera;
  private renderer: THREE.WebGLRenderer | null = null;
  private container: HTMLElement | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private disposed = false;

  constructor() {
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(45, 1, 0.1, 10000);
    this.camera.position.set(0, 100, 100);
  }

  public mount(container: HTMLElement): { ok: boolean; error?: string } {
    if (this.disposed) {
      return { ok: false, error: "ThreeSceneBridge has already been disposed." };
    }
    this.container = container;
    try {
      this.renderer = new THREE.WebGLRenderer({
        alpha: true,
        antialias: true,
        powerPreference: "default",
      });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      this.renderer.setClearColor(0x000000, 0);
      this.updateSize();
      container.appendChild(this.renderer.domElement);

      this.resizeObserver = new ResizeObserver(() => this.updateSize());
      this.resizeObserver.observe(container);
      this.render();
      return { ok: true };
    } catch (err) {
      return {
        ok: false,
        error:
          err instanceof Error
            ? err.message
            : "WebGL is unavailable for Three.js overlay.",
      };
    }
  }

  public updateSize(): void {
    if (!this.container || !this.renderer) return;
    const width = Math.max(1, this.container.clientWidth);
    const height = Math.max(1, this.container.clientHeight);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
    this.render();
  }

  public render(): void {
    if (!this.renderer) return;
    this.renderer.render(this.scene, this.camera);
  }

  public getObjectCount(): number {
    return this.scene.children.length;
  }

  public dispose(): void {
    this.disposed = true;
    this.resizeObserver?.disconnect();
    this.resizeObserver = null;
    if (this.renderer) {
      this.renderer.domElement.remove();
      this.renderer.dispose();
      this.renderer = null;
    }
    this.container = null;
  }
}
