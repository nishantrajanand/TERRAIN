export type ProvenanceType =
  | "verified"
  | "source_reported"
  | "derived"
  | "estimated"
  | "simulated"
  | "unavailable";
export type FreshnessType = "fresh" | "stale" | "forecast" | "unavailable";
export type ProviderAvailability = "available" | "unavailable" | "key_unset" | "degraded";
export type QualityStatus = "validated" | "unvalidated" | "modelled" | "derived" | "unavailable";
export type CalibrationStatus =
  | "calibrated"
  | "uncalibrated"
  | "unknown"
  | "not_applicable_model"
  | "unavailable";

export interface EnvironmentalObservation {
  parameter: string;
  label: string;
  value: number | null;
  unit: string;
  lat: number;
  lon: number;
  observation_time: string | null;
  retrieved_at: string;
  provider: string;
  source_id: string | null;
  provenance: ProvenanceType;
  freshness: FreshnessType;
  is_forecast: boolean;
  quality_note: string | null;
  resolution_km: number | null;
  quality_status?: QualityStatus;
  calibration_status?: CalibrationStatus;
  source_fields?: Record<string, unknown>;
}

export interface EnvironmentalStation {
  id: string;
  name: string;
  station_type: "air_quality_model" | "air_quality_station" | "weather_grid" | "noise_sensor";
  lat: number;
  lon: number;
  provider: string;
  provenance: ProvenanceType;
  freshness: FreshnessType;
  observation_time: string | null;
  retrieved_at?: string | null;
  primary_parameter: string | null;
  primary_value: number | null;
  primary_unit: string | null;
  quality_status?: QualityStatus;
  calibration_status?: CalibrationStatus;
  measurements: EnvironmentalObservation[];
  attribution: string;
  source_fields?: Record<string, unknown>;
}

export interface AirQualitySeriesPoint {
  timestamp: string;
  is_forecast: boolean;
  pm2_5: number | null;
  pm10: number | null;
  nitrogen_dioxide: number | null;
  sulphur_dioxide: number | null;
  carbon_monoxide: number | null;
  ozone: number | null;
}

export interface AirQualityResponse {
  available: boolean;
  location_name: string | null;
  lat: number;
  lon: number;
  provider: string;
  attribution: string;
  provenance: ProvenanceType;
  freshness: FreshnessType;
  observation_time: string | null;
  retrieved_at: string;
  cached: boolean;
  us_aqi: number | null;
  us_aqi_category?: string | null;
  european_aqi: number | null;
  european_aqi_note?: string;
  aqi_standard_note: string;
  pollutants: EnvironmentalObservation[];
  stations: EnvironmentalStation[];
  history: AirQualitySeriesPoint[];
  warnings: string[];
  error: string | null;
}

export interface WeatherHourlyPoint {
  timestamp: string;
  is_forecast: boolean;
  temperature_2m_c: number | null;
  surface_temperature_0cm_c: number | null;
  relative_humidity_pct: number | null;
  precipitation_mm: number | null;
  wind_speed_kph: number | null;
  wind_direction_deg: number | null;
  cloud_cover_pct: number | null;
}

export interface WeatherResponse {
  available: boolean;
  location_name: string | null;
  lat: number;
  lon: number;
  timezone: string | null;
  provider: string;
  attribution: string;
  provenance: ProvenanceType;
  freshness: FreshnessType;
  observation_time: string | null;
  retrieved_at: string;
  cached: boolean;
  current: EnvironmentalObservation[];
  hourly: WeatherHourlyPoint[];
  warnings: string[];
  error: string | null;
}

export interface HeatGridCell {
  id: string;
  lat: number;
  lon: number;
  half_size_deg: number;
  air_temp_c: number | null;
  surface_temp_0cm_c: number | null;
  wind_speed_kph: number | null;
  wind_direction_deg: number | null;
  precipitation_mm: number | null;
  relative_humidity_pct: number | null;
  resolution_km: number;
  provenance: ProvenanceType;
  freshness: FreshnessType;
}

export interface TemperatureHeatResponse {
  available: boolean;
  location_name: string | null;
  lat: number;
  lon: number;
  provider: string;
  attribution: string;
  provenance: ProvenanceType;
  freshness: FreshnessType;
  observation_time: string | null;
  retrieved_at: string;
  cached: boolean;
  air_temperature_c: EnvironmentalObservation | null;
  surface_temperature_c: EnvironmentalObservation | null;
  grid_resolution_km: number | null;
  grid_cells: HeatGridCell[];
  min_air_temp_c: number | null;
  max_air_temp_c: number | null;
  note: string;
  warnings: string[];
  error: string | null;
}

export interface NoiseResponse {
  available: boolean;
  location_name: string | null;
  lat: number;
  lon: number;
  provider: string;
  provenance: ProvenanceType;
  freshness: FreshnessType;
  retrieved_at: string;
  stations: EnvironmentalStation[];
  note: string;
  error: string | null;
}

export interface EnvironmentalProviderMeta {
  id: string;
  name: string;
  domain: "weather" | "air_quality" | "temperature_heat" | "noise";
  endpoint: string;
  key_required: boolean;
  status: ProviderAvailability;
  default_provenance: ProvenanceType;
  license_note: string;
  coverage_note: string;
  attribution: string;
  rate_limit_note?: string;
  non_commercial_only?: boolean;
}

export interface EnvironmentStatusResponse {
  module: string;
  providers: EnvironmentalProviderMeta[];
  approved_ai_tools: string[];
}

export interface EnvironmentAnalyticsResponse {
  location_name: string | null;
  lat: number;
  lon: number;
  retrieved_at: string;
  air_quality: AirQualityResponse;
  weather: WeatherResponse;
  temperature: TemperatureHeatResponse;
  noise: NoiseResponse;
  summary_observations: EnvironmentalObservation[];
  station_count: number;
  physical_station_count?: number;
  model_grid_count?: number;
  unavailable_domains: string[];
}

export interface EnvironmentAIQueryResponse {
  tool_called: string;
  used_ollama: boolean;
  summary: string;
  provenance: ProvenanceType;
  tool_result: Record<string, unknown>;
}

export interface EnvironmentLayerToggles {
  stations: boolean;
  heatGrid: boolean;
  windVectors: boolean;
  rainfall: boolean;
  noiseStations: boolean;
}
