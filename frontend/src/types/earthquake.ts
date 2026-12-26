export type EarthquakeModelStatus =
  | "READY"
  | "RUNNING"
  | "PAUSED"
  | "COMPLETED"
  | "STOPPED"
  | "ERROR"
  | "DATA UNAVAILABLE";

export type EarthquakeProvenance =
  | "VERIFIED"
  | "DERIVED"
  | "ESTIMATED"
  | "USER_DEFINED"
  | "SIMULATED"
  | "UNAVAILABLE";

export type AttenuationProfile = "standard" | "rapid" | "gradual" | "custom";
export type ShakingCategory = "none" | "low" | "moderate" | "high" | "very_high";
export type VulnerabilityIndicator =
  | "INSUFFICIENT_DATA"
  | "UNKNOWN"
  | "LOW_INDICATOR"
  | "MODERATE_INDICATOR"
  | "ELEVATED_INDICATOR";

export interface ShakingLegendItem {
  category: ShakingCategory;
  label: string;
  min_index: number;
  max_index: number | null;
  color: string;
}

export interface EarthquakeScenarioConfig {
  epicentre_lat: number | null;
  epicentre_lon: number | null;
  magnitude_mw: number;
  focal_depth_km: number;
  analysis_radius_km: number;
  attenuation_profile: AttenuationProfile;
  attenuation_slope: number;
  site_amplification_factor: number;
  reference_pga_g: number | null;
  wave_sweep_km_per_s: number;
  grid_resolution_m: number;
  max_cells: number;
  time_step_s: number;
  max_duration_s: number;
  random_seed: number;
}

export interface EarthquakeEventItem {
  seq: number;
  sim_time_s: number;
  event_type: string;
  message: string;
  provenance: EarthquakeProvenance;
}

export interface EarthquakeGridMeta {
  rows: number;
  cols: number;
  total_cells: number;
  cells_within_radius: number;
  cell_height_m: number;
  cell_width_m: number;
  cell_area_m2: number;
  grid_footprint_km2: number;
  analysis_radius_km: number;
  attenuation_exponent: number;
  attenuation_profile: AttenuationProfile;
}

export interface EarthquakeShakingCell {
  row: number;
  col: number;
  south: number;
  west: number;
  north: number;
  east: number;
  epicentral_distance_km: number;
  hypocentral_distance_km: number;
  shaking_index: number;
  category: ShakingCategory;
  assumed_pga_g: number | null;
  wave_reached: boolean;
}

export interface EarthquakeDistanceRing {
  radius_km: number;
  label: string;
  epicentre_lat: number;
  epicentre_lon: number;
}

export interface EarthquakeBuildingItem {
  building_id: string;
  name: string | null;
  category: string | null;
  epicentral_distance_km: number;
  shaking_index: number;
  shaking_category: ShakingCategory;
  assumed_pga_g: number | null;
  vulnerability_indicator: VulnerabilityIndicator;
  material_tag: string | null;
  material_provenance: EarthquakeProvenance;
  construction_year: string | null;
  year_provenance: EarthquakeProvenance;
  height_m: number | null;
  height_provenance: EarthquakeProvenance;
  levels: number | null;
  levels_provenance: EarthquakeProvenance;
  data_completeness: "partial" | "insufficient";
  note: string;
}

export interface EarthquakeInfraItem {
  infra_id: string;
  name: string | null;
  layer: string;
  category: string | null;
  epicentral_distance_km: number;
  shaking_index: number;
  shaking_category: ShakingCategory;
  assumed_pga_g: number | null;
  provenance: EarthquakeProvenance;
  note: string;
}

export interface EarthquakeLayerCoverage {
  // Client-reported preprocessing metadata (NOT independently verified by server)
  client_reported_loaded?: number | null;
  client_reported_eligible_in_radius?: number | null;
  client_reported_duplicates_removed?: number | null;
  client_reported_missing_ids?: number | null;
  client_selection_method?: string | null;
  client_metadata_supplied?: boolean;

  // Server-verified metadata (computed strictly from received payload)
  submitted_count?: number;
  server_duplicates_removed?: number;
  server_unique_count?: number;
  server_missing_ids?: number;
  server_in_radius_count?: number;
  server_outside_radius_count?: number;
  server_analyzed_count?: number;
  server_unanalyzed_count?: number;
  server_returned_count?: number;

  // Summary / compatibility fields (never summing client + server duplicates)
  loaded: number;
  deduplicated: number;
  duplicates_removed: number;
  missing_ids: number;
  eligible_in_radius: number;
  submitted: number;
  analyzed: number;
  omitted: number;
  coverage_pct: number;
  truncated: boolean;
  selection_method: string;
  trust_boundary_note?: string;
}

export interface EarthquakeStateResponse {
  scenario_id: string;
  model_status: EarthquakeModelStatus;
  model_version: string;
  epicentre_lat: number;
  epicentre_lon: number;
  magnitude_mw: number;
  focal_depth_km: number;
  analysis_radius_km: number;
  attenuation_profile: AttenuationProfile;
  attenuation_exponent: number;
  site_amplification_factor: number;
  reference_pga_g: number | null;
  sim_time_s: number;
  max_duration_s: number;
  time_step_s: number;
  step_count: number;
  progress_pct: number;
  wave_sweep_radius_km: number;
  peak_shaking_index: number;
  exposed_cells: number;
  exposed_buildings_count: number;
  total_buildings_checked: number;
  unknown_vulnerability_count: number;
  insufficient_data_count?: number;
  unknown_vulnerability_only_count?: number;
  confirmed_indicator_count?: number;
  buildings_truncated?: boolean;
  buildings_coverage_pct?: number;
  building_duplicates_removed?: number;
  building_client_duplicates_removed?: number | null;
  exposed_infrastructure_count: number;
  total_infrastructure_checked: number;
  infrastructure_truncated?: boolean;
  infra_duplicates_removed?: number;
  infra_client_duplicates_removed?: number | null;
  geological_data_status: "DATA UNAVAILABLE";
  provenance: EarthquakeProvenance;
  disclaimer: string;
  updated_at: string;
}

export interface EarthquakeShakingResponse {
  scenario_id: string;
  unit: "relative_index_0_100";
  is_validated_gmpe: boolean;
  is_physical_mmi: boolean;
  is_observed_pga: boolean;
  reference_pga_user_defined: boolean;
  epicentre_lat: number;
  epicentre_lon: number;
  wave_sweep_radius_km: number;
  peak_index: number;
  exposed_cells: number;
  returned_cells: number;
  truncated: boolean;
  cells: EarthquakeShakingCell[];
  rings: EarthquakeDistanceRing[];
  legend: ShakingLegendItem[];
  provenance: EarthquakeProvenance;
  note: string;
}

export interface EarthquakeBuildingsResponse {
  scenario_id: string;
  total_checked: number;
  exposed_count: number;
  unknown_or_insufficient_count: number;
  insufficient_data_count?: number;
  unknown_count?: number;
  confirmed_indicator_count?: number;
  unavailable_attributes_count?: number;
  duplicates_removed?: number;
  server_duplicates_removed?: number;
  client_reported_duplicates_removed?: number | null;
  missing_ids_count?: number;
  server_missing_ids_count?: number;
  server_unique_count?: number;
  server_in_radius_count?: number;
  server_outside_radius_count?: number;
  server_unanalyzed_count?: number;
  coverage?: EarthquakeLayerCoverage | null;
  trust_boundary_note?: string;
  by_category: Record<string, number>;
  by_vulnerability: Record<string, number>;
  returned_count: number;
  items: EarthquakeBuildingItem[];
  limitation: string;
  disclaimer: string;
}

export interface EarthquakeInfrastructureResponse {
  scenario_id: string;
  total_checked: number;
  exposed_count: number;
  duplicates_removed?: number;
  server_duplicates_removed?: number;
  client_reported_duplicates_removed?: number | null;
  missing_ids_count?: number;
  server_missing_ids_count?: number;
  server_unique_count?: number;
  server_in_radius_count?: number;
  server_outside_radius_count?: number;
  server_unanalyzed_count?: number;
  truncated?: boolean;
  layer_coverage?: Record<string, EarthquakeLayerCoverage>;
  trust_boundary_note?: string;
  by_layer: Record<string, number>;
  by_category: Record<string, number>;
  returned_count: number;
  items: EarthquakeInfraItem[];
  limitation: string;
  disclaimer: string;
}

export interface EarthquakeDiagnosticsResponse {
  scenario_id: string;
  model_version: string;
  model_status: EarthquakeModelStatus;
  config: EarthquakeScenarioConfig;
  grid: EarthquakeGridMeta | null;
  computation_ms: number;
  geological_data_status: "DATA UNAVAILABLE";
  missing_inputs: string[];
  assumptions: string[];
  limitations: string[];
  warnings: string[];
  events: EarthquakeEventItem[];
  disclaimer: string;
  updated_at: string;
}

export interface EarthquakeProvenanceEntry {
  field: string;
  source: string;
  provenance: EarthquakeProvenance;
  note: string;
}

export interface EarthquakeProvenanceResponse {
  scenario_id: string;
  model_version: string;
  is_validated_gmpe: boolean;
  entries: EarthquakeProvenanceEntry[];
  disclaimer: string;
}

export interface EarthquakeLayerToggles {
  epicentre: boolean;
  rings: boolean;
  heatmap: boolean;
  buildings: boolean;
  infrastructure: boolean;
  sweepWave: boolean;
}
