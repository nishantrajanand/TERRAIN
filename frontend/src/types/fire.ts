export type FireScenarioMode = "URBAN_FIRE" | "VEGETATION_FIRE" | "HEAT_EXPOSURE";
export type FireModelStatus =
  | "READY"
  | "RUNNING"
  | "PAUSED"
  | "COMPLETED"
  | "STOPPED"
  | "ERROR"
  | "DATA UNAVAILABLE";

export type FireProvenance =
  | "VERIFIED"
  | "DERIVED"
  | "ESTIMATED"
  | "USER_DEFINED"
  | "SIMULATED"
  | "UNAVAILABLE";

export type CellBurnState = "UNBURNABLE" | "UNBURNED" | "BURNING" | "BURNED" | "NODATA";
export type FuelClass =
  | "vegetation_wooded"
  | "vegetation_grass_park"
  | "urban_assumed"
  | "mixed_assumed"
  | "non_fuel_water"
  | "non_fuel_road"
  | "non_fuel_barrier"
  | "unknown"
  | "unavailable";

export type HeatCategory = "none" | "low" | "moderate" | "high" | "extreme";

export interface FireHeatLegendItem {
  category: HeatCategory;
  label: string;
  min_index: number;
  max_index: number | null;
  color: string;
}

export interface FireIgnitionPoint {
  lat: number;
  lon: number;
  label: string;
}

export interface FireScenarioConfig {
  mode: FireScenarioMode;
  ignition_lat: number | null;
  ignition_lon: number | null;
  additional_ignitions: FireIgnitionPoint[];
  wind_speed_kmh: number;
  wind_from_deg: number;
  use_live_weather: boolean;
  ambient_temp_c: number | null;
  relative_humidity_pct: number | null;
  fuel_moisture_pct: number;
  assume_urban_fuel: boolean;
  assume_vegetation_fuel: boolean;
  roads_as_barriers: boolean;
  default_fuel_load_factor: number;
  base_spread_prob: number;
  burn_duration_s: number;
  stochastic_variation: boolean;
  heat_decay_m: number;
  heat_wind_stretch: number;
  heat_exposure_radius_m: number;
  grid_resolution_m: number;
  max_cells: number;
  time_step_s: number;
  max_duration_s: number;
  random_seed: number;
}

export interface FireWindInput {
  wind_speed_kmh: number;
  wind_from_deg: number;
  wind_to_deg: number;
  ambient_temp_c: number | null;
  relative_humidity_pct: number | null;
  source_type: "open_meteo_current_nwp" | "open_meteo_forecast" | "user_defined" | "unavailable";
  source_label: string;
  is_forecast: boolean;
  timestamp: string | null;
  provenance: FireProvenance;
}

export interface FireGridMeta {
  rows: number;
  cols: number;
  total_cells: number;
  cell_height_m: number;
  cell_width_m: number;
  cell_area_m2: number;
  bbox_area_km2: number;
  grid_footprint_km2: number;
  eligible_fuel_cells: number;
  unburnable_cells: number;
  nodata_cells: number;
  unknown_fuel_cells: number;
  vegetation_cells: number;
  urban_assumed_cells: number;
  water_barrier_cells: number;
  road_barrier_cells: number;
  fuel_counts: Record<string, number>;
  dem_attached: boolean;
  dem_valid_cells: number;
  dem_source_resolution_m: number | null;
  provenance_summary: Record<string, number>;
}

export interface FireEventItem {
  seq: number;
  sim_time_s: number;
  event_type: string;
  message: string;
  provenance: FireProvenance;
  details: Record<string, unknown>;
}

export interface FireSpreadCell {
  row: number;
  col: number;
  south: number;
  west: number;
  north: number;
  east: number;
  state: CellBurnState;
  fuel_class: FuelClass;
  fuel_provenance: FireProvenance;
  burn_elapsed_s: number;
  is_front: boolean;
}

export interface FireSpreadSeriesPoint {
  step: number;
  sim_time_s: number;
  burning_cells: number;
  burned_cells: number;
  new_burning_cells: number;
  affected_area_km2: number;
  burned_area_km2: number;
  spread_direction_deg: number | null;
}

export interface FireStateResponse {
  scenario_id: string;
  mode: FireScenarioMode;
  model_status: FireModelStatus;
  model_version: string;
  sim_time_s: number;
  max_duration_s: number;
  time_step_s: number;
  step_count: number;
  progress_pct: number;
  ignition_points: FireIgnitionPoint[];
  active_burning_cells: number;
  burned_cells: number;
  unburned_eligible_cells: number;
  unburnable_cells: number;
  nodata_cells: number;
  fire_front_cells: number;
  affected_area_km2: number;
  burned_area_km2: number;
  spread_direction_deg: number | null;
  fuel_exhausted: boolean;
  wind: FireWindInput | null;
  fuel_moisture_pct: number;
  fuel_moisture_provenance: FireProvenance;
  heat_peak_index: number;
  heat_exposed_cells: number;
  provenance: FireProvenance;
  disclaimer: string;
  updated_at: string;
}

export interface FireSpreadResponse {
  scenario_id: string;
  mode: FireScenarioMode;
  model_status: FireModelStatus;
  truncated: boolean;
  total_reported_cells: number;
  returned_cells: number;
  cells: FireSpreadCell[];
  front_cells: FireSpreadCell[];
  series: FireSpreadSeriesPoint[];
  spread_direction_deg: number | null;
  wind_to_deg: number;
  wind_speed_kmh: number;
  provenance: FireProvenance;
  disclaimer: string;
}

export interface FireHeatCell {
  row: number;
  col: number;
  south: number;
  west: number;
  north: number;
  east: number;
  heat_index: number;
  category: HeatCategory;
  exposure_duration_s: number;
  distance_to_fire_m: number;
}

export interface FireHeatResponse {
  scenario_id: string;
  mode: FireScenarioMode;
  unit: "relative_index_0_100";
  is_physical_temperature: boolean;
  is_radiative_flux_kw_m2: boolean;
  peak_index: number;
  mean_exposed_index: number;
  exposed_cells: number;
  returned_cells: number;
  truncated: boolean;
  cells: FireHeatCell[];
  legend: FireHeatLegendItem[];
  wind_stretch_applied: boolean;
  provenance: FireProvenance;
  note: string;
}

export interface FireBuildingExposureItem {
  building_id: string;
  name: string | null;
  classification: string | null;
  exposed: boolean;
  in_fire_zone: boolean;
  exposure_category: HeatCategory;
  relative_heat_index: number;
  distance_to_fire_m: number | null;
  exposure_duration_s: number;
  note: string;
  provenance: FireProvenance;
}

export interface FireRoadExposureItem {
  road_id: string;
  name: string | null;
  road_class: string | null;
  exposed: boolean;
  in_fire_zone: boolean;
  exposure_category: HeatCategory;
  relative_heat_index: number;
  distance_to_fire_m: number | null;
  exposure_duration_s: number;
  note: string;
  provenance: FireProvenance;
}

export interface FireExposureSummary {
  scenario_id: string;
  mode: FireScenarioMode;
  total_buildings_checked: number;
  exposed_buildings_count: number;
  in_fire_zone_buildings_count: number;
  buildings: FireBuildingExposureItem[];
  total_roads_checked: number;
  exposed_roads_count: number;
  in_fire_zone_roads_count: number;
  roads: FireRoadExposureItem[];
  exposed_vegetation_cells: number;
  geometry_limitation: string;
  provenance: FireProvenance;
  disclaimer: string;
}

export interface FireDiagnosticsResponse {
  scenario_id: string;
  mode: FireScenarioMode;
  model_version: string;
  model_status: FireModelStatus;
  disclaimer: string;
  config: FireScenarioConfig;
  grid: FireGridMeta | null;
  wind: FireWindInput | null;
  computation_ms: number;
  missing_inputs: string[];
  assumptions: string[];
  limitations: string[];
  warnings: string[];
  events: FireEventItem[];
  provenance_summary: Record<string, string>;
  updated_at: string;
}

export interface FireLayerToggles {
  activeFire: boolean;
  burnedArea: boolean;
  fuelEligibility: boolean;
  heatExposure: boolean;
  buildingExposure: boolean;
  roadExposure: boolean;
  windDirection: boolean;
}
