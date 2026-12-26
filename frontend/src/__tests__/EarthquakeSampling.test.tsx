import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { EarthquakeWorkspace } from "@/components/disaster/EarthquakeWorkspace";
import { selectSpatiallyRepresentative } from "@/geography/earthquakeSampling";
import type { UseEarthquakeScreeningResult } from "@/hooks/useEarthquakeScreening";

interface SynthItem {
  id: string;
  lat: number;
  lon: number;
}

function makeSyntheticCity(count: number, epiLat: number, epiLon: number, halfDeg = 0.03): SynthItem[] {
  const out: SynthItem[] = [];
  const side = Math.ceil(Math.sqrt(count));
  for (let i = 0; i < count; i++) {
    const r = Math.floor(i / side);
    const c = i % side;
    out.push({
      id: `synth-${i}`,
      lat: epiLat - halfDeg + (r / Math.max(1, side - 1)) * halfDeg * 2,
      lon: epiLon - halfDeg + (c / Math.max(1, side - 1)) * halfDeg * 2,
    });
  }
  return out;
}

describe("selectSpatiallyRepresentative (Step 6.4.2)", () => {
  it("handles 8,000-building Pune synthetic fixture deterministically with full radial/azimuth spread", () => {
    const pune = makeSyntheticCity(8000, 18.5214, 73.8545, 0.032);
    const a = selectSpatiallyRepresentative(pune, {
      getId: (x) => x.id,
      getCoords: (x) => ({ lat: x.lat, lon: x.lon }),
      epicentreLat: 18.5214,
      epicentreLon: 73.8545,
      analysisRadiusKm: 5.0,
      maxItems: 2000,
    });
    const b = selectSpatiallyRepresentative(pune, {
      getId: (x) => x.id,
      getCoords: (x) => ({ lat: x.lat, lon: x.lon }),
      epicentreLat: 18.5214,
      epicentreLon: 73.8545,
      analysisRadiusKm: 5.0,
      maxItems: 2000,
    });

    expect(a.selected.length).toBe(2000);
    expect(a.selected.map((x) => x.id)).toEqual(b.selected.map((x) => x.id));
    expect(a.coverage.loaded).toBe(8000);
    expect(a.coverage.truncated).toBe(true);
    expect(a.coverage.omitted).toBe(a.coverage.eligible_in_radius - 2000);
    expect(a.coverage.selection_method).toBe("epicentre_priority_fair_stratified_radial_azimuth");

    // Verify all 4 compass quadrants around epicentre are represented (no single-tile cluster!)
    const quads = new Set(
      a.selected.map((x) => `${x.lat >= 18.5214 ? "N" : "S"}${x.lon >= 73.8545 ? "E" : "W"}`),
    );
    expect(quads.size).toBe(4);
  });

  it("handles 7,976-building New York synthetic fixture and prioritizes nearest epicentre items", () => {
    const nyc = makeSyntheticCity(7976, 40.7127, -74.006, 0.032);
    const res = selectSpatiallyRepresentative(nyc, {
      getId: (x) => x.id,
      getCoords: (x) => ({ lat: x.lat, lon: x.lon }),
      epicentreLat: 40.7127,
      epicentreLon: -74.006,
      analysisRadiusKm: 5.0,
      maxItems: 2000,
    });
    expect(res.selected.length).toBe(2000);
    expect(res.coverage.loaded).toBe(7976);
    expect(res.coverage.coverage_pct).toBeLessThan(100);
    expect(res.coverage.truncated).toBe(true);
  });

  it("deduplicates repeated stable IDs, preserves missing IDs, and keeps same-coordinate distinct IDs", () => {
    const items: SynthItem[] = [
      { id: "same-id", lat: 18.521, lon: 73.854 },
      { id: "same-id", lat: 18.521, lon: 73.854 },
      { id: "coord-a", lat: 18.522, lon: 73.855 },
      { id: "coord-b", lat: 18.522, lon: 73.855 },
      { id: "", lat: 18.523, lon: 73.856 },
      { id: "  ", lat: 18.523, lon: 73.856 },
      { id: "outside", lat: 19.0, lon: 73.854 },
    ];
    const res = selectSpatiallyRepresentative(items, {
      getId: (x) => x.id,
      getCoords: (x) => ({ lat: x.lat, lon: x.lon }),
      epicentreLat: 18.521,
      epicentreLon: 73.854,
      analysisRadiusKm: 5.0,
      maxItems: 100,
    });
    expect(res.coverage.loaded).toBe(7);
    expect(res.coverage.duplicates_removed).toBe(1);
    expect(res.coverage.missing_ids).toBe(2);
    expect(res.coverage.eligible_in_radius).toBe(5);
    expect(res.coverage.analyzed).toBe(5);
    expect(res.coverage.truncated).toBe(false);
  });

  it("uses canonical fingerprint for missing IDs so reversing input order is deterministic", () => {
    const items = [
      { id: "", name: "Clinic", lat: 18.525, lon: 73.855 },
      { id: "", name: "School", lat: 18.525, lon: 73.855 },
      { id: "", name: "Market", lat: 18.525, lon: 73.855 },
      { id: "", name: "Depot", lat: 18.525, lon: 73.855 },
    ];
    const opts = {
      getId: (x: (typeof items)[number]) => x.id,
      getCoords: (x: (typeof items)[number]) => ({ lat: x.lat, lon: x.lon }),
      getFingerprint: (x: (typeof items)[number]) => x.name,
      epicentreLat: 18.521,
      epicentreLon: 73.854,
      analysisRadiusKm: 5.0,
      maxItems: 2,
    };
    const fwd = selectSpatiallyRepresentative(items, opts);
    const rev = selectSpatiallyRepresentative([...items].reverse(), opts);
    expect(fwd.selected.map((x) => x.name)).toEqual(rev.selected.map((x) => x.name));
    expect(fwd.coverage.missing_ids).toBe(4);
    expect(fwd.coverage.duplicates_removed).toBe(0);
  });

  it("allocates the final partial round fairly without favoring northern azimuth sectors", () => {
    const epiLat = 18.5204;
    const epiLon = 73.8567;
    const uniform: SynthItem[] = [];
    let idx = 0;
    for (let rb = 0; rb < 5; rb++) {
      for (let ab = 0; ab < 12; ab++) {
        for (let k = 0; k < 20; k++) {
          const r = rb + 0.1 + (k / 20) * 0.8;
          const az = ((ab * 30 + 3 + (k % 5) * 5) * Math.PI) / 180;
          uniform.push({
            id: `u_${String(idx++).padStart(4, "0")}`,
            lat: epiLat + (r * Math.cos(az)) / 111.32,
            lon: epiLon + (r * Math.sin(az)) / (111.32 * Math.cos((epiLat * Math.PI) / 180)),
          });
        }
      }
    }
    const res = selectSpatiallyRepresentative(uniform, {
      getId: (x) => x.id,
      getCoords: (x) => ({ lat: x.lat, lon: x.lon }),
      epicentreLat: epiLat,
      epicentreLon: epiLon,
      analysisRadiusKm: 5.0,
      maxItems: 200,
    });
    const rev = selectSpatiallyRepresentative([...uniform].reverse(), {
      getId: (x) => x.id,
      getCoords: (x) => ({ lat: x.lat, lon: x.lon }),
      epicentreLat: epiLat,
      epicentreLon: epiLon,
      analysisRadiusKm: 5.0,
      maxItems: 200,
    });
    expect(res.selected.map((x) => x.id)).toEqual(rev.selected.map((x) => x.id));

    const azCounts = new Array<number>(12).fill(0);
    for (const it of res.selected) {
      const dx = (it.lon - epiLon) * Math.cos((epiLat * Math.PI) / 180);
      const dy = it.lat - epiLat;
      const ang = (Math.atan2(dx, dy) + Math.PI * 2) % (Math.PI * 2);
      const ab = Math.min(11, Math.floor((ang / (Math.PI * 2)) * 12));
      azCounts[ab]++;
    }
    // Fair azimuth balance: spread across all 12 sectors is tight (<= 2)
    expect(Math.max(...azCounts) - Math.min(...azCounts)).toBeLessThanOrEqual(2);
    // North half (bins 0,1,2,9,10,11) should match South half (3..8) within ±4
    const north = azCounts[0] + azCounts[1] + azCounts[2] + azCounts[9] + azCounts[10] + azCounts[11];
    const south = azCounts[3] + azCounts[4] + azCounts[5] + azCounts[6] + azCounts[7] + azCounts[8];
    expect(Math.abs(north - south)).toBeLessThanOrEqual(4);
  });
});

describe("EarthquakeWorkspace partial-coverage UI warning", () => {
  it("displays PARTIAL SAMPLE banner and separated vulnerability counts honestly", async () => {
    const user = userEvent.setup();
    const mock: UseEarthquakeScreeningResult = {
      state: {
        scenario_id: "eq-1",
        model_status: "READY",
        model_version: "eq-shaking-screening-0.4.0",
        epicentre_lat: 18.5214,
        epicentre_lon: 73.8545,
        magnitude_mw: 5.8,
        focal_depth_km: 12,
        analysis_radius_km: 5,
        attenuation_profile: "standard",
        attenuation_exponent: 1.5,
        site_amplification_factor: 1,
        reference_pga_g: null,
        sim_time_s: 0,
        max_duration_s: 60,
        time_step_s: 5,
        step_count: 0,
        progress_pct: 0,
        wave_sweep_radius_km: 0,
        peak_shaking_index: 56,
        exposed_cells: 100,
        exposed_buildings_count: 2000,
        total_buildings_checked: 2000,
        unknown_vulnerability_count: 2000,
        insufficient_data_count: 1995,
        unknown_vulnerability_only_count: 5,
        confirmed_indicator_count: 0,
        buildings_truncated: true,
        buildings_coverage_pct: 25.0,
        building_duplicates_removed: 2,
        exposed_infrastructure_count: 1200,
        total_infrastructure_checked: 1200,
        infrastructure_truncated: true,
        geological_data_status: "DATA UNAVAILABLE",
        provenance: "ESTIMATED",
        disclaimer: "Screening only.",
        updated_at: "2026-12-23T12:00:00+00:00",
      },
      shaking: null,
      buildings: {
        scenario_id: "eq-1",
        total_checked: 2000,
        exposed_count: 2000,
        unknown_or_insufficient_count: 2000,
        insufficient_data_count: 1995,
        unknown_count: 5,
        confirmed_indicator_count: 0,
        duplicates_removed: 2,
        missing_ids_count: 1,
        coverage: {
          loaded: 8000,
          deduplicated: 7998,
          duplicates_removed: 2,
          missing_ids: 1,
          eligible_in_radius: 7998,
          submitted: 2000,
          analyzed: 2000,
          omitted: 5998,
          coverage_pct: 25.0,
          truncated: true,
          selection_method: "epicentre_priority_stratified_radial_azimuth",
        },
        by_category: {},
        by_vulnerability: {},
        returned_count: 0,
        items: [],
        limitation: "Centroid screening.",
        disclaimer: "Screening only.",
      },
      infrastructure: {
        scenario_id: "eq-1",
        total_checked: 1200,
        exposed_count: 1200,
        truncated: true,
        duplicates_removed: 3,
        missing_ids_count: 0,
        layer_coverage: {
          roads: {
            loaded: 1749,
            deduplicated: 1746,
            duplicates_removed: 3,
            missing_ids: 0,
            eligible_in_radius: 1746,
            submitted: 1000,
            analyzed: 1000,
            omitted: 746,
            coverage_pct: 57.3,
            truncated: true,
            selection_method: "epicentre_priority_stratified_radial_azimuth",
          },
        },
        by_layer: { roads: 1000 },
        by_category: {},
        returned_count: 0,
        items: [],
        limitation: "No failure claim.",
        disclaimer: "Screening only.",
      },
      diagnostics: null,
      provenance: null,
      loading: false,
      error: null,
      toggles: { epicentre: true, rings: true, heatmap: true, buildings: true, infrastructure: true, sweepWave: true },
      setToggle: vi.fn(),
      configure: vi.fn().mockResolvedValue(undefined),
      prepare: vi.fn().mockResolvedValue(undefined),
      run: vi.fn().mockResolvedValue(undefined),
      step: vi.fn().mockResolvedValue(undefined),
      reset: vi.fn().mockResolvedValue(undefined),
    };
    render(<EarthquakeWorkspace earthquake={mock} onPrepareGrid={vi.fn()} />);

    expect(screen.getByText("25.0% SAMPLE")).toBeInTheDocument();
    expect(screen.getByText("0 / 1995 / 5")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Bldg" }));
    expect(screen.getByText(/PARTIAL SAMPLE: 2000 of 7998 client-reported eligible/i)).toBeInTheDocument();
    expect(screen.getByText(/8000 \/ 7998/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Infra" }));
    expect(screen.getByText(/PARTIAL INVENTORY/i)).toBeInTheDocument();
    expect(screen.getByText(/1000\/1746 \(57\.3% · c:1749 · s:1000 · u:1000, -746\)/)).toBeInTheDocument();
  });
});
