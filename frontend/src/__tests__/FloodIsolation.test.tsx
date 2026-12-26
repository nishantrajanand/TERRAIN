import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useFloodScreening } from "@/hooks/useFloodScreening";
import * as api from "@/services/floodService";

vi.mock("@/services/floodService");

describe("flood scenario isolation", () => {
  it("ignores a run that finishes after the scenario changed", async () => {
    let finish: () => void = () => {};
    vi.mocked(api.runFloodScreening).mockReturnValue(new Promise<any>((done) => (finish = () => done({}))));
    vi.mocked(api.fetchFloodState).mockResolvedValue({} as any);
    vi.mocked(api.fetchFloodDiagnostics).mockResolvedValue({} as any);
    vi.mocked(api.fetchFloodExtent).mockResolvedValue({ total_inundated_cells: 1, cells: [] } as any);
    vi.mocked(api.fetchFloodFlow).mockResolvedValue({ vectors: [] } as any);
    const hook = renderHook(({ id }) => useFloodScreening(id, true), { initialProps: { id: "a" } });
    let pending: Promise<void> = Promise.resolve();
    act(() => void (pending = hook.result.current.run(1)));
    await act(async () => hook.rerender({ id: "b" }));
    await act(async () => { finish(); await pending; });
    expect(hook.result.current.extent).toBeNull();
    expect(hook.result.current.notice).toBeNull();
    expect(hook.result.current.loading).toBe(false);
  });
});
