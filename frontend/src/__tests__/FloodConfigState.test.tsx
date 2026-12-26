import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FloodWorkspace } from "@/components/disaster/FloodWorkspace";
import { useFloodScreening } from "@/hooks/useFloodScreening";

let rejectConfig = false;
function stubBackend() {
  rejectConfig = false;
  vi.stubGlobal("fetch", async (url: RequestInfo | URL) => {
    const path = String(url);
    if (rejectConfig && path.endsWith("/configure")) {
      return new Response(JSON.stringify({ error: { message: "rejected by test" } }), { status: 400 });
    }
    const body = path.endsWith("/state") ? undefined : { terrain: null, cells: [], vectors: [] };
    return new Response(
      JSON.stringify(
        body ?? {
          model_status: "READY", flood_type: "WATER_LEVEL", sim_time_s: 0, step_count: 0,
          inundated_area_km2: 0, inundated_cells: 0, max_depth_m: null, mean_depth_m: null,
          total_volume_m3: 0, terrain_coverage_pct: 0, terrain_resolution_m: null,
          provenance: "unavailable", legend: [],
        },
      ),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  });
}

function Harness({ id }: { id: string }) {
  const flood = useFloodScreening(id, true);
  return <FloodWorkspace flood={flood} onComputeExposure={() => {}} />;
}

const type = () => screen.getByLabelText("Flood type selector") as HTMLSelectElement;
const level = () => screen.getByLabelText("Water Level (m MSL)") as HTMLInputElement;
const click = async (name: string) => {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
  });
};

describe("flood configuration state", () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("drops old flood output when the configuration changes", async () => {
    stubBackend();
    const { result } = renderHook(() => useFloodScreening("a", true));
    await act(() => result.current.run(1));
    expect(result.current.extent).not.toBeNull();
    await act(() => result.current.configure({ flood_type: "WATER_LEVEL", water_level_m: 5 }));
    expect(result.current.extent).toBeNull();
    expect(result.current.flow).toBeNull();
  });

  it("does not carry flood output into another scenario", async () => {
    stubBackend();
    const { result, rerender } = renderHook(({ id }) => useFloodScreening(id, true), {
      initialProps: { id: "a" },
    });
    await act(() => result.current.run(1));
    await act(async () => rerender({ id: "b" }));
    expect(result.current.extent).toBeNull();
  });

  it("restores each scenario's applied configuration", async () => {
    stubBackend();
    const view = render(<Harness id="a" />);
    await click("Cfg");
    fireEvent.change(type(), { target: { value: "WATER_LEVEL" } });
    fireEvent.change(level(), { target: { value: "5" } });
    await click("Apply Flood Config");
    expect(screen.getByRole("status").textContent).toBe("Flood configuration applied.");

    await act(async () => view.rerender(<Harness id="b" />));
    expect(type().value).toBe("PLUVIAL");

    await act(async () => view.rerender(<Harness id="a" />));
    expect(type().value).toBe("WATER_LEVEL");
    expect(level().value).toBe("5");
  });

  it("shows a rejected configuration as an error", async () => {
    stubBackend();
    render(<Harness id="a" />);
    await click("Cfg");
    rejectConfig = true;
    await click("Apply Flood Config");
    expect(screen.getByRole("alert").textContent).toBe("rejected by test");
  });
});
