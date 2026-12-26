// Paste into the browser console on the MIRROR map, once per quality profile.
// Drives the same 20 s orbit + tilt each time, then downloads a JSON result.
(async () => {
  const canvas = document.querySelector(".cesium-widget canvas");
  if (!canvas) return console.error("Open the map view first.");
  const debug = window.__MIRROR_DEBUG__;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const longTasks = [];
  const observer = new PerformanceObserver((l) => longTasks.push(...l.getEntries().map((e) => e.duration)));
  observer.observe({ entryTypes: ["longtask"] });

  const rect = canvas.getBoundingClientRect();
  const x = rect.left + rect.width / 2;
  const y = rect.top + rect.height / 2;
  const send = (target, type, cx, cy, button) =>
    target.dispatchEvent(new PointerEvent(type, { bubbles: true, pointerId: 7, button, clientX: cx, clientY: cy }));

  async function measure(seconds, move) {
    const times = [];
    const first = longTasks.length;
    const start = performance.now();
    let last = await frame();
    while (performance.now() - start < seconds * 1000) {
      if (move) move((performance.now() - start) / 1000);
      const now = await frame();
      times.push(now - last);
      last = now;
    }
    await wait(100);
    const sorted = [...times].sort((a, b) => a - b);
    const tasks = longTasks.slice(first);
    return {
      frames: times.length,
      meanFps: +(1000 / (times.reduce((a, b) => a + b, 0) / times.length)).toFixed(1),
      medianFrameMs: +sorted[Math.floor(sorted.length / 2)].toFixed(1),
      p95FrameMs: +sorted[Math.floor(sorted.length * 0.95)].toFixed(1),
      longTasks: tasks.length,
      longTaskTotalMs: Math.round(tasks.reduce((a, b) => a + b, 0)),
    };
  }

  async function drag(button) {
    send(canvas, "pointerdown", x, y, button);
    const result = await measure(10, (t) => {
      const offset = 150 * Math.sin((t * Math.PI) / 5);
      send(window, "pointermove", button === 0 ? x + offset : x, button === 2 ? y + offset / 3 : y, button);
    });
    // End away from the start point so no click is registered.
    send(window, "pointerup", x + 20, y + 20, button);
    return result;
  }

  console.log("Measuring for 25 s. Do not touch the mouse.");
  const idle = await measure(5);
  const orbit = await drag(0);
  const tilt = await drag(2);
  observer.disconnect();

  const gl = document.createElement("canvas").getContext("webgl2");
  const info = gl && gl.getExtension("WEBGL_debug_renderer_info");
  const report = {
    renderer: info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : "unavailable",
    profile: debug?.getRenderingSettings?.().qualityProfile ?? "unknown",
    settings: debug?.getRenderingSettings?.() ?? null,
    primitives: debug?.getPrimitives?.() ?? null,
    camera: debug?.getCamera?.() ?? null,
    devicePixelRatio: window.devicePixelRatio,
    drawingBuffer: [canvas.width, canvas.height],
    cssSize: [Math.round(rect.width), Math.round(rect.height)],
    jsHeapMb: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576) : null,
    idle, orbit, tilt,
  };
  console.log(report);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }));
  link.download = `mirror_perf_${report.profile}.json`;
  link.click();
})();
