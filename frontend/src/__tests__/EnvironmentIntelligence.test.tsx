import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { EnvironmentAnalyticsView } from "@/components/environment/EnvironmentAnalyticsView";
import { EnvironmentPanel } from "@/components/environment/EnvironmentPanel";
import type { UseEnvironmentDataResult } from "@/hooks/useEnvironmentData";
import type { EnvironmentAnalyticsResponse } from "@/types/environment";

vi.mock("echarts", () => ({
  init: () => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
  }),
}));

const SAMPLE_ANALYTICS: EnvironmentAnalyticsResponse = {
  location_name: "Pune",
  lat: 18.52,
  lon: 73.85,
  retrieved_at: "2026-12-23T12:00:00+00:00",
  station_count: 1,
  unavailable_domains: ["noise"],
  summary_observations: [],
  air_quality: {
    available: true,
    location_name: "Pune",
    lat: 18.52,
    lon: 73.85,
    provider: "Open-Meteo Air Quality (CAMS)",
    attribution: "Open-Meteo (CC BY 4.0)",
    provenance: "estimated",
    freshness: "fresh",
    observation_time: "2026-12-23T12:00",
    retrieved_at: "2026-12-23T12:00:00+00:00",
    cached: false,
    us_aqi: 108,
    us_aqi_category: "Unhealthy for Sensitive Groups",
    european_aqi: 56,
    aqi_standard_note: "US/EU AQI model estimates.",
    pollutants: [
      {
        parameter: "pm2_5",
        label: "PM2.5",
        value: 38.2,
        unit: "µg/m³",
        lat: 18.52,
        lon: 73.85,
        observation_time: "2026-12-23T12:00",
        retrieved_at: "2026-12-23T12:00:00+00:00",
        provider: "Open-Meteo Air Quality (CAMS)",
        source_id: "open-meteo-cams",
        provenance: "estimated",
        freshness: "fresh",
        is_forecast: false,
        quality_note: "Model estimate",
        resolution_km: 11,
      },
    ],
    stations: [
      {
        id: "openmeteo-cams:18.52:73.85",
        name: "Pune Model Grid Point (CAMS)",
        station_type: "air_quality_model",
        lat: 18.52,
        lon: 73.85,
        provider: "Open-Meteo Air Quality (CAMS)",
        provenance: "estimated",
        freshness: "fresh",
        observation_time: "2026-12-23T12:00",
        primary_parameter: "pm2_5",
        primary_value: 38.2,
        primary_unit: "µg/m³",
        measurements: [],
        attribution: "Open-Meteo (CC BY 4.0)",
      },
    ],
    history: [
      {
        timestamp: "2026-12-23T11:00",
        is_forecast: false,
        pm2_5: 35.0,
        pm10: 68.0,
        nitrogen_dioxide: 22.0,
        sulphur_dioxide: 9.0,
        carbon_monoxide: 390.0,
        ozone: 55.0,
      },
    ],
    warnings: [],
    error: null,
  },
  weather: {
    available: true,
    location_name: "Pune",
    lat: 18.52,
    lon: 73.85,
    timezone: "Asia/Kolkata",
    provider: "Open-Meteo Weather",
    attribution: "Open-Meteo (CC BY 4.0)",
    provenance: "estimated",
    freshness: "fresh",
    observation_time: "2026-12-23T12:00",
    retrieved_at: "2026-12-23T12:00:00+00:00",
    cached: false,
    current: [
      {
        parameter: "temperature_2m",
        label: "Air Temperature (2m)",
        value: 28.4,
        unit: "°C",
        lat: 18.52,
        lon: 73.85,
        observation_time: "2026-12-23T12:00",
        retrieved_at: "2026-12-23T12:00:00+00:00",
        provider: "Open-Meteo Weather",
        source_id: "open-meteo-forecast",
        provenance: "estimated",
        freshness: "fresh",
        is_forecast: false,
        quality_note: null,
        resolution_km: 9,
      },
    ],
    hourly: [
      {
        timestamp: "2026-12-23T13:00",
        is_forecast: true,
        temperature_2m_c: 29.8,
        surface_temperature_0cm_c: 35.9,
        relative_humidity_pct: 42,
        precipitation_mm: 1.4,
        wind_speed_kph: 13.0,
        wind_direction_deg: 275,
        cloud_cover_pct: 35,
      },
    ],
    warnings: [],
    error: null,
  },
  temperature: {
    available: true,
    location_name: "Pune",
    lat: 18.52,
    lon: 73.85,
    provider: "Open-Meteo Grid (NWP)",
    attribution: "Open-Meteo (CC BY 4.0)",
    provenance: "estimated",
    freshness: "fresh",
    observation_time: "2026-12-23T12:00",
    retrieved_at: "2026-12-23T12:00:00+00:00",
    cached: false,
    air_temperature_c: {
      parameter: "temperature_2m",
      label: "Air Temperature (2m)",
      value: 28.4,
      unit: "°C",
      lat: 18.52,
      lon: 73.85,
      observation_time: "2026-12-23T12:00",
      retrieved_at: "2026-12-23T12:00:00+00:00",
      provider: "Open-Meteo Grid (NWP)",
      source_id: "open-meteo-air-2m",
      provenance: "estimated",
      freshness: "fresh",
      is_forecast: false,
      quality_note: null,
      resolution_km: 4.4,
    },
    surface_temperature_c: {
      parameter: "soil_temperature_0cm",
      label: "Surface Temp Proxy (0 cm)",
      value: 34.2,
      unit: "°C",
      lat: 18.52,
      lon: 73.85,
      observation_time: "2026-12-23T12:00",
      retrieved_at: "2026-12-23T12:00:00+00:00",
      provider: "Open-Meteo Grid (NWP)",
      source_id: "open-meteo-surface-0cm",
      provenance: "estimated",
      freshness: "fresh",
      is_forecast: false,
      quality_note: "NOT satellite LST",
      resolution_km: 4.4,
    },
    grid_resolution_km: 4.4,
    grid_cells: [],
    min_air_temp_c: 27.0,
    max_air_temp_c: 30.2,
    note: "Modelled air and surface proxy temperatures (not satellite LST).",
    warnings: [],
    error: null,
  },
  noise: {
    available: false,
    location_name: "Pune",
    lat: 18.52,
    lon: 73.85,
    provider: "None",
    provenance: "unavailable",
    freshness: "unavailable",
    retrieved_at: "2026-12-23T12:00:00+00:00",
    stations: [],
    note: "Calibrated decibel (dB) noise measurements are UNAVAILABLE for this location.",
    error: null,
  },
};

function makeEnvMock(overrides?: Partial<UseEnvironmentDataResult>): UseEnvironmentDataResult {
  return {
    status: {
      module: "environment",
      approved_ai_tools: ["get_air_quality", "get_weather"],
      providers: [
        {
          id: "open_meteo_weather",
          name: "Open-Meteo Weather API",
          domain: "weather",
          endpoint: "https://api.open-meteo.com/v1/forecast",
          key_required: false,
          status: "available",
          default_provenance: "estimated",
          license_note: "CC BY 4.0",
          coverage_note: "Global",
          attribution: "Open-Meteo",
        },
        {
          id: "noise_monitoring",
          name: "Calibrated Noise Sensor Feed",
          domain: "noise",
          endpoint: "unconfigured",
          key_required: false,
          status: "unavailable",
          default_provenance: "unavailable",
          license_note: "None",
          coverage_note: "Unavailable",
          attribution: "None",
        },
      ],
    },
    analytics: SAMPLE_ANALYTICS,
    loading: false,
    error: null,
    layerToggles: {
      stations: true,
      heatGrid: false,
      windVectors: false,
      rainfall: false,
      noiseStations: true,
    },
    selectedStationId: null,
    setLayerToggle: vi.fn(),
    setSelectedStationId: vi.fn(),
    refresh: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe("EnvironmentPanel", () => {
  it("renders ESTIMATED and UNAVAILABLE provenance badges and switches across all tabs", async () => {
    const user = userEvent.setup();
    const env = makeEnvMock();
    render(
      <EnvironmentPanel
        environment={env}
        locationName="Pune"
        onClose={vi.fn()}
        onOpenAnalytics={vi.fn()}
      />,
    );

    expect(screen.getAllByText("ESTIMATED").length).toBeGreaterThan(0);
    expect(screen.getByText(/Unhealthy for Sensitive Groups/)).toBeInTheDocument();
    expect(screen.getAllByText("UNAVAILABLE").length).toBeGreaterThan(0);
    expect(screen.getByText(/Open-Meteo\.com \(CC BY 4\.0\)/)).toBeInTheDocument();
    expect(screen.getByText(/non-commercial use only/i)).toBeInTheDocument();
    expect(screen.getByText("Physical Stations")).toBeInTheDocument();
    expect(screen.getByText("Model Grid Points")).toBeInTheDocument();
    expect(screen.getByText(/38\.2/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "AQ" }));
    expect(screen.getByText("Pune Model Grid Point (CAMS)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Weather" }));
    expect(screen.getByText(/Next Forecast Points/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Heat" }));
    expect(screen.getByText(/Soil temperature \(0 cm\)/)).toBeInTheDocument();
    expect(screen.getByText(/Satellite LST/)).toBeInTheDocument();
    expect(screen.getByText(/34\.2 °C/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Noise" }));
    expect(screen.getByText(/Calibrated decibel \(dB\) noise measurements are UNAVAILABLE/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Src" }));
    expect(screen.getByText("Open-Meteo Weather API")).toBeInTheDocument();
  });

  it("toggles map layers and calls refresh", async () => {
    const user = userEvent.setup();
    const env = makeEnvMock();
    render(
      <EnvironmentPanel
        environment={env}
        locationName="Pune"
        onClose={vi.fn()}
        onOpenAnalytics={vi.fn()}
      />,
    );

    await user.click(screen.getByLabelText("Heat Grid (Est.)"));
    expect(env.setLayerToggle).toHaveBeenCalledWith("heatGrid", true);

    await user.click(screen.getByRole("button", { name: "Refresh Data" }));
    expect(env.refresh).toHaveBeenCalledTimes(1);
  });
});

describe("EnvironmentAnalyticsView", () => {
  it("shows honest empty state before data is loaded", () => {
    render(
      <EnvironmentAnalyticsView
        analytics={null}
        loading={false}
        onRefresh={vi.fn()}
        onBackToMap={vi.fn()}
      />,
    );
    expect(screen.getByText(/No environmental data retrieved yet/)).toBeInTheDocument();
  });

  it("renders all 6 ECharts chart titles when analytics data is available", () => {
    render(
      <EnvironmentAnalyticsView
        analytics={SAMPLE_ANALYTICS}
        loading={false}
        onRefresh={vi.fn()}
        onBackToMap={vi.fn()}
      />,
    );
    expect(screen.getByText(/PM2\.5 History & Short-Term Forecast/)).toBeInTheDocument();
    expect(screen.getByText(/PM10 History & Short-Term Forecast/)).toBeInTheDocument();
    expect(screen.getByText(/Air temperature at 2 m vs Soil temperature at 0 cm/)).toBeInTheDocument();
    expect(screen.getByText(/Precipitation \/ Rainfall/)).toBeInTheDocument();
    expect(screen.getByText(/Wind Speed at 10m/)).toBeInTheDocument();
    expect(screen.getByText(/Current Pollutant Comparison/)).toBeInTheDocument();
  });
});
