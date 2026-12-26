import type { DisasterProvenanceType } from "@/types/disaster";

export type FloodType = "PLUVIAL" | "WATER_LEVEL";
export type FloodModelStatus = "READY" | "RUNNING" | "PAUSED" | "COMPLETED" | "ERROR" | "DATA UNAVAILABLE";
export type DepthCategory = "none" | "shallow" | "moderate" | "significant" | "deep";
export type ExposureCategory = "none" | "low" | "moderate" | "high";

export interface FloodDepthLegendItem {
  category: DepthCategory;
  label: string;
  min_m: number;
  max_m: number | null;
  color: string;
}

export interface FloodRainfallInput {
  intensity_mm_hr: number;
  duration_min: number;
  source_type: "open_meteo_observed" | "open_meteo_forecast" | "user_defined" | "unavailable";
  source_label: string;
  timestamp: string | null;
  is_forecast: boolean;
  provenance: DisasterProvenanceType;
}

export interface FloodScenarioConfig {
  flood_type: FloodType;
  rainfall_intensity_mm_hr: number;
  rainfall_duration_min: number;
  use_live_rainfall: boolean;
  water_level_m: number | null;
  water_level_datum: string;
  water_level_source: string;
  initial_water_depth_m: number;
  infiltration_mm_hr: number;
  grid_resolution_m: number;
  max_cells: number;
  time_step_s: number;
  max_duration_s: number;
  random_seed: number;
}

export interface FloodTerrainDiagnostics {
  provider: string;
  tile_zoom: number;
  native_resolution_m: number;
  source_dem_resolution_m?: number;
  grid_resolution_m: number;
  grid_cell_height_m?: number;
  grid_cell_width_m?: number;
  cell_area_m2?: number;
  grid_representation?: string;
  is_downsampled?: boolean;
  bbox_area_km2?: number;
  grid_footprint_km2?: number;
  valid_terrain_area_km2?: number;
  rows: number;
  cols: number;
  total_cells: number;
  valid_cells: number;
  missing_cells: number;
  coverage_pct: number;
  min_elevation_m: number | null;
  max_elevation_m: number | null;
  pits_filled: number;
  flow_accumulation_unit?: string;
  tiles_requested: number;
  tiles_loaded: number;
  tiles_failed: number;
  retrieved_at: string;
  vertical_datum: string;
  provenance: DisasterProvenanceType;
  warnings: string[];
}

export interface FloodExtentCell {
  row: number;
  col: number;
  south: number;
  west: number;
  north: number;
  east: number;
  elevation_m: number;
  depth_m: number;
  category: DepthCategory;
  flow_accumulation: number;
}

export interface FloodFlowVector {
  lat: number;
  lon: number;
  to_lat: number;
  to_lon: number;
  slope_deg: number;
  accumulation: number;
}

export interface BuildingExposureItem {
  building_id: string;
  name: string | null;
  classification: string | null;
  exposed: boolean;
  exposure_category: ExposureCategory;
  estimated_depth_m: number | null;
  terrain_elevation_m: number | null;
  note: string;
  provenance: DisasterProvenanceType;
}

export interface RoadExposureItem {
  road_id: string;
  name: string | null;
  road_class: string | null;
  exposed: boolean;
  exposure_category: ExposureCategory;
  estimated_depth_m: number | null;
  terrain_elevation_m: number | null;
  note: string;
  provenance: DisasterProvenanceType;
}

export interface FloodExposureSummary {
  scenario_id: string;
  total_buildings_checked: number;
  exposed_buildings_count: number;
  buildings: BuildingExposureItem[];
  total_roads_checked: number;
  exposed_roads_count: number;
  roads: RoadExposureItem[];
  note: string;
  provenance: DisasterProvenanceType;
}

export interface FloodDiagnosticsResponse {
  scenario_id: string;
  model_version: string;
  disclaimer: string;
  model_status: FloodModelStatus;
  flood_type: FloodType;
  terrain: FloodTerrainDiagnostics | null;
  rainfall: FloodRainfallInput | null;
  water_level_m: number | null;
  water_level_source: string | null;
  water_level_datum: string | null;
  computation_ms: number;
  missing_inputs: string[];
  assumptions: string[];
  limitations: string[];
  warnings: string[];
}

export interface FloodWaterBalance {
  inundation_threshold_m: number;
  initial_volume_m3: number;
  cumulative_rainfall_depth_mm: number;
  rainfall_input_volume_m3: number;
  cumulative_infiltration_depth_mm: number;
  infiltration_loss_volume_m3: number;
  boundary_outflow_volume_m3: number;
  retained_total_volume_m3: number;
  inundated_volume_m3: number;
  sub_threshold_volume_m3: number;
  clamped_overflow_volume_m3: number;
  mass_balance_residual_m3: number;
}

export interface FloodStateResponse {
  scenario_id: string;
  model_status: FloodModelStatus;
  model_version: string;
  disclaimer: string;
  flood_type: FloodType;
  sim_time_s: number;
  max_duration_s: number;
  time_step_s: number;
  step_count: number;
  progress_pct: number;
  inundation_threshold_m?: number;
  inundated_cells: number;
  inundated_area_km2: number;
  max_depth_m: number | null;
  mean_depth_m: number | null;
  mean_depth_valid_domain_m?: number | null;
  total_volume_m3: number;
  total_domain_water_volume_m3?: number;
  water_balance?: FloodWaterBalance;
  terrain_coverage_pct: number;
  missing_data_pct: number;
  terrain_resolution_m: number | null;
  rainfall: FloodRainfallInput | null;
  water_level_m: number | null;
  water_level_datum: string | null;
  legend: FloodDepthLegendItem[];
  provenance: DisasterProvenanceType;
  updated_at: string;
}

export interface FloodExtentResponse {
  scenario_id: string;
  model_version: string;
  truncated: boolean;
  total_inundated_cells: number;
  simplified?: boolean;
  max_depth_m?: number | null;
  returned_cells: number;
  cells: FloodExtentCell[];
  legend: FloodDepthLegendItem[];
  provenance: DisasterProvenanceType;
  disclaimer: string;
}

export interface FloodFlowResponse {
  scenario_id: string;
  model_version: string;
  returned_vectors: number;
  vectors: FloodFlowVector[];
  provenance: DisasterProvenanceType;
  note: string;
}

export interface FloodLayerToggles {
  extent: boolean;
  depthColors: boolean;
  flowDirections: boolean;
  buildingExposure: boolean;
  roadExposure: boolean;
}
