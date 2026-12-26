import { describe, expect, it } from "vitest";
import { buildSession } from "@/services/sessionSnapshot";

describe("assistant session snapshot", () => {
  it("is bounded and leaves missing data empty", () => {
    const buildings = Array.from({ length: 5000 }, (_, i) => ({ name: `b${i}`, polygon: [[0, 0]] }));
    const s = buildSession({ city: null, camera: null, area: { buildings }, environment: null, map: { layers: [], selected: null } });
    expect(s.buildings?.total).toBe(5000);
    expect(s.buildings?.named).toHaveLength(200);
    expect(JSON.stringify(s)).not.toContain("polygon");
    expect(s.environment).toBeNull();
  });
});
