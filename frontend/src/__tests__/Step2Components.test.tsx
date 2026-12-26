import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DiagnosticsPanel } from "@/components/geography/DiagnosticsPanel";
import { FeatureInspector } from "@/components/geography/FeatureInspector";
import { LayerManager } from "@/components/geography/LayerManager";
import { LocationSearchModal } from "@/components/geography/LocationSearchModal";
import { getCity3DProviders } from "@/geography/cityProviders";
import { sanitizePolygonRing } from "@/geography/layerBuilder";
import { ApiError } from "@/services/apiClient";
import type { LayerUIState, SelectedFeatureInfo } from "@/types/geography";

const SAMPLE_LAYERS: LayerUIState[] = [
  {
    id: "buildings",
    label: "Buildings",
    visible: true,
    status: "ready",
    featureCount: 12,
    quality: "real",
    source: "OSM Overpass",
    attribution: "© OpenStreetMap contributors",
    note: "5 real / 7 estimated",
  },
  {
    id: "roads",
    label: "Roads",
    visible: true,
    status: "ready",
    featureCount: 8,
    quality: "real",
    source: "OSM Overpass",
    attribution: "© OpenStreetMap contributors",
    note: null,
  },
  {
    id: "tunnels",
    label: "Tunnels",
    visible: true,
    status: "empty",
    featureCount: 0,
    quality: "real",
    source: "OSM Overpass",
    attribution: "© OpenStreetMap contributors",
    note: "No mapped tunnels.",
  },
];

describe("Step 2 LayerManager & Category Filters", () => {
  it("renders feature counts, stale-cache badge, and toggles building & infra category filters", async () => {
    const onToggleBuildingCategory = vi.fn();
    const onToggleInfraCategory = vi.fn();
    const onClearFilters = vi.fn();
    const onToggleLayer = vi.fn();
    const user = userEvent.setup();

    render(
      <LayerManager
        layers={SAMPLE_LAYERS}
        isOpen={true}
        dataOrigin="stale_cache"
        buildingCounts={{ residential: 7, commercial: 5 }}
        infraCounts={{ primary: 3, hospital: 1 }}
        filters={{ buildingCategories: ["commercial"], infraCategories: [] }}
        onToggleOpen={() => {}}
        onToggleLayer={onToggleLayer}
        onToggleBuildingCategory={onToggleBuildingCategory}
        onToggleInfraCategory={onToggleInfraCategory}
        onClearFilters={onClearFilters}
      />,
    );

    expect(screen.getByText("STALE CACHE")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("8")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Category Filters/i }));
    await user.click(screen.getByRole("button", { name: /Residential/i }));
    expect(onToggleBuildingCategory).toHaveBeenCalledWith("residential");

    await user.click(screen.getByRole("button", { name: /hospital/i }));
    expect(onToggleInfraCategory).toHaveBeenCalledWith("hospital");

    await user.click(screen.getByRole("button", { name: "All" }));
    expect(onClearFilters).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Toggle Roads" }));
    expect(onToggleLayer).toHaveBeenCalledWith("roads");
  });
});

describe("Step 2 FeatureInspector", () => {
  it("shows structured building info, height quality badge, and expandable raw OSM tags", async () => {
    const onClear = vi.fn();
    const user = userEvent.setup();
    const feature: SelectedFeatureInfo = {
      id: "building:123",
      layer: "buildings",
      category: "healthcare",
      title: "City Hospital",
      subtitle: "Estimated height (not verified)",
      coordinates: { lat: 19.9975, lon: 73.7898 },
      heightM: 12.8,
      heightSource: "osm_levels_estimated",
      heightQuality: "estimated",
      levels: 4,
      levelsQuality: "real",
      lastFetchedAt: "2026-12-22T12:00:00Z",
      source: "OpenStreetMap Overpass API",
      attribution: "© OpenStreetMap contributors",
      attributes: {
        "OSM ID": "123",
        Category: "Healthcare",
        Height: "12.8 m (estimated)",
      },
      rawTags: { building: "hospital", "building:levels": "4", amenity: "hospital" },
    };

    render(<FeatureInspector feature={feature} onClear={onClear} />);

    expect(screen.getByText("City Hospital")).toBeInTheDocument();
    expect(screen.getByText("estimated")).toBeInTheDocument();
    expect(screen.getByText("12.8 m (estimated)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Original OSM Tags/i }));
    expect(screen.getByText("building:levels")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(onClear).toHaveBeenCalled();
  });
});

describe("Step 2.2 Building Polygon Sanitization", () => {
  it("strips closing duplicate and consecutive duplicate vertices cleanly", () => {
    const cleaned = sanitizePolygonRing([
      [73.85, 18.52],
      [73.85, 18.52],
      [73.851, 18.52],
      [73.851, 18.521],
      [73.85, 18.521],
      [73.85, 18.52],
    ]);
    expect(cleaned).toHaveLength(4);
  });

  it("rejects degenerate or out-of-range polygon rings", () => {
    expect(sanitizePolygonRing([[73.85, 18.52], [73.85, 18.52]])).toBeNull();
    expect(sanitizePolygonRing([[999, 18.52], [73.85, 18.52], [73.851, 18.521]])).toBeNull();
  });
});

describe("3D Map Engine Upgrade — Diagnostics & City Providers", () => {
  it("renders truthful 3D building pipeline diagnostics", async () => {
    const onClose = vi.fn();
    const onChangeQuality = vi.fn();
    const user = userEvent.setup();
    render(
      <DiagnosticsPanel
        diagnostics={{
          activeProvider: "OSM Procedural 3D Buildings",
          terrainProvider: "Ellipsoid (WGS84)",
          imageryProvider: "OpenStreetMap Raster",
          tilesetStatus: "fallback (local OSM extrusion)",
          renderMode: "batched_primitive",
          received: 1920,
          validGeometry: 1920,
          converted: 1920,
          primitivesCreated: 3,
          primitivesReady: true,
          addedToScene: 1920,
          visible: 1920,
          pickedCount: 1,
          rejected: 0,
          rejectionReasons: {},
          realHeight: 28,
          estimatedHeight: 1892,
          providerNote: "Extruded OSM footprints.",
        }}
        cameraTelemetry={{ altitudeM: 220, pitchDeg: -30, headingDeg: 22 }}
        inputTelemetry={{
          wheelEventsReceived: 4,
          lastWheelDelta: -120,
          lastInteraction: "wheel_zoom_in",
        }}
        webglRenderer="ANGLE (NVIDIA RTX 5060)"
        renderError={null}
        qualityMode="balanced"
        onChangeQualityMode={onChangeQuality}
        onClose={onClose}
      />,
    );

    expect(screen.getByText("OSM Procedural 3D Buildings")).toBeInTheDocument();
    expect(screen.getByText("wheel_zoom_in")).toBeInTheDocument();
    expect(screen.getByText("28 / 1892")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Perf" }));
    expect(onChangeQuality).toHaveBeenCalledWith("performance");
    await user.click(screen.getByRole("button", { name: "Close 3D diagnostics" }));
    expect(onClose).toHaveBeenCalled();
  });

  it("auto-selects free keyless OpenFreeMap Global 3D when paid keys are unset", () => {
    const cfg = getCity3DProviders();
    expect(cfg.selected).toBe("osm_extrusion");
    expect(cfg.providers.find((p) => p.id === "reearth_buildings")?.available).toBe(true);
    expect(cfg.providers.find((p) => p.id === "osm_extrusion")?.available).toBe(true);
    expect(cfg.providers.find((p) => p.id === "google_3d_tiles")?.configured).toBe(false);
    expect(cfg.providers.find((p) => p.id === "cesium_osm_buildings")?.configured).toBe(false);
    expect(cfg.fallbackReason).toBeNull();
  });

  it("falls back cleanly with explanation when requesting an unconfigured provider", () => {
    const cfg = getCity3DProviders("google_3d_tiles");
    expect(cfg.selected).toBe("osm_extrusion");
    expect(cfg.explicitOverride).toBe(true);
    expect(cfg.fallbackReason).toMatch(/Google Photorealistic 3D Tiles/i);
    expect(cfg.fallbackReason).toMatch(/falling back to OpenFreeMap Global 3D/i);
  });

  it("shows honest Unavailable counts and separates hidden metadata for external 3D Tiles providers", () => {
    render(
      <DiagnosticsPanel
        diagnostics={{
          activeProvider: "Re:Earth Buildings",
          terrainProvider: "AWS Terrarium DEM",
          imageryProvider: "Esri World Imagery",
          tilesetStatus: "156 tiles loaded",
          renderMode: "3d_tiles",
          externalTilesetActive: true,
          renderedCountAvailable: false,
          metadataBuildings: 6500,
          proceduralSuppressed: true,
          buildingCountNote: "Active 3D Tiles provider does not expose a unique building count.",
          received: 6500,
          validGeometry: 0,
          converted: 0,
          primitivesCreated: 0,
          primitivesReady: false,
          addedToScene: 0,
          visible: 0,
          pickedCount: 1,
          rejected: 0,
          rejectionReasons: {},
          realHeight: 0,
          estimatedHeight: 0,
          estimatedVramMb: 17,
          providerNote: "Overture + OSM 3D Tiles 1.1",
        }}
        cameraTelemetry={{ altitudeM: 994, pitchDeg: -42, headingDeg: 0 }}
        inputTelemetry={{
          wheelEventsReceived: 0,
          lastWheelDelta: null,
          lastInteraction: "none",
        }}
        webglRenderer="ANGLE (NVIDIA RTX 5060)"
        renderError={null}
        qualityMode="balanced"
        onChangeQualityMode={() => {}}
        onClose={() => {}}
      />,
    );

    expect(screen.getByText("Buildings (Rendered)")).toBeInTheDocument();
    expect(screen.queryByText("0 / 6500")).not.toBeInTheDocument();
    expect(screen.getByText("6500 (OpenFreeMap)")).toBeInTheDocument();
    expect(screen.getAllByText("Unavailable")).toHaveLength(2);
    expect(screen.getByText("~17 MB")).toBeInTheDocument();
  });

  it("displays LayerManager countLabel override when provided", () => {
    render(
      <LayerManager
        layers={[
          {
            id: "buildings",
            label: "Buildings",
            visible: true,
            status: "ready",
            featureCount: 0,
            countLabel: "—",
            quality: "estimated",
            source: "Re:Earth Buildings",
            attribution: "Re:Earth / Overture / OSM",
            note: "External 3D Tiles active",
          },
        ]}
        isOpen={true}
        dataOrigin="live"
        buildingCounts={{}}
        infraCounts={{}}
        filters={{ buildingCategories: [], infraCategories: [] }}
        onToggleOpen={() => {}}
        onToggleLayer={() => {}}
        onToggleBuildingCategory={() => {}}
        onToggleInfraCategory={() => {}}
        onClearFilters={() => {}}
      />,
    );
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});

describe("LocationSearchModal error handling", () => {
  it("shows clear backend unavailable message instead of raw Failed to fetch", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    const user = userEvent.setup();
    render(
      <LocationSearchModal
        isOpen={true}
        isFirstLaunch={true}
        recentLocations={[]}
        onSelectLocation={() => {}}
      />,
    );
    await user.type(
      screen.getByRole("textbox", { name: "Geographical location search" }),
      "New York",
    );
    const alert = await screen.findByRole("alert", {}, { timeout: 2500 });
    expect(alert.textContent).toMatch(/Backend unavailable/i);
    expect(alert.textContent).not.toMatch(/^Failed to fetch$/i);
    vi.unstubAllGlobals();
  });

  it("distinguishes Nominatim unreachable, timeout, and rate limit errors", async () => {
    const cases: [string, RegExp][] = [
      ["geocoding_unavailable", /Nominatim unreachable/i],
      ["geocoding_timeout", /timed out/i],
      ["geocoding_rate_limited", /Rate limit/i],
    ];
    for (const [code, pattern] of cases) {
      vi.stubGlobal(
        "fetch",
        vi.fn(async () => {
          return new Response(
            JSON.stringify({ error: { code, message: `Server ${code}` } }),
            { status: 503, headers: { "Content-Type": "application/json" } },
          );
        }),
      );
      const user = userEvent.setup();
      const { unmount } = render(
        <LocationSearchModal
          isOpen={true}
          isFirstLaunch={true}
          recentLocations={[]}
          onSelectLocation={() => {}}
        />,
      );
      await user.type(
        screen.getByRole("textbox", { name: "Geographical location search" }),
        `TestCity${code.length}`,
      );
      const alert = await screen.findByRole("alert", {}, { timeout: 2500 });
      expect(alert.textContent).toMatch(pattern);
      unmount();
      vi.unstubAllGlobals();
    }
    expect(new ApiError("msg", 503, "geocoding_unavailable").code).toBe("geocoding_unavailable");
  });
});
