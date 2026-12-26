export type DisasterType = "FLOOD" | "FIRE" | "EARTHQUAKE" | "EVACUATION";

export type ScenarioLifecycleStatus =
  | "draft"
  | "configured"
  | "validated"
  | "running"
  | "paused"
  | "completed"
  | "stopped"
  | "error";

export type DisasterProvenanceType =
  | "verified"
  | "derived"
  | "estimated"
  | "simulated"
  | "unavailable";

export interface GeoBoundingBox {
  south: number;
  west: number;
  north: number;
  east: number;
}

export interface DisasterResourceLimits {
  max_duration_s: number;
  max_area_km2: number;
  max_objects: number;
  max_concurrent_scenarios: number;
  max_event_history: number;
  max_update_hz: number;
  min_time_step_s: number;
  max_time_step_s: number;
  execution_mode: "cpu_first";
}

export interface DisasterInputDataRef {
  input_id: string;
  dataset: string;
  label: string;
  source: string;
  available: boolean;
  provenance: DisasterProvenanceType;
  unit: string;
  timestamp: string | null;
  note: string;
}

export interface DisasterScenarioConfig {
  time_step_s: number;
  max_duration_s: number;
  random_seed: number;
  max_objects: number;
  target_update_hz: number;
  parameters: Record<string, unknown>;
}

export interface DisasterEvent {
  seq: number;
  event_type: string;
  sim_time_s: number;
  timestamp: string;
  message: string;
  provenance: DisasterProvenanceType;
  details: Record<string, unknown>;
}

export interface DisasterScenarioTypeMeta {
  scenario_type: DisasterType;
  label: string;
  framework_only: boolean;
  planned_step: string;
  model_version: string;
  description: string;
  required_inputs: string[];
  supported_units: Record<string, string>;
  assumptions: string[];
  limitations: string[];
}

export interface DisasterScenarioRecord {
  scenario_id: string;
  scenario_type: DisasterType;
  name: string;
  location_name: string;
  location_id: string | null;
  center_lat: number;
  center_lon: number;
  bbox: GeoBoundingBox;
  area_km2: number;
  config_version: string;
  model_version: string;
  framework_only: boolean;
  status: ScenarioLifecycleStatus;
  config: DisasterScenarioConfig;
  input_refs: DisasterInputDataRef[];
  provenance: DisasterProvenanceType;
  assumptions: string[];
  limitations: string[];
  sim_time_s: number;
  step_count: number;
  rng_state_digest: string;
  active_objects: number;
  event_count: number;
  created_at: string;
  updated_at: string;
  last_error: string | null;
}

export interface DisasterScenarioCreatePayload {
  scenario_type: DisasterType;
  name: string;
  location_name: string;
  location_id?: string | null;
  bbox: GeoBoundingBox;
  config: Partial<DisasterScenarioConfig>;
}

export interface DisasterValidationResult {
  scenario_id: string;
  valid: boolean;
  status: ScenarioLifecycleStatus;
  errors: string[];
  warnings: string[];
  resource_usage: Record<string, unknown>;
  input_refs: DisasterInputDataRef[];
}

export interface DisasterStatusResponse {
  module: string;
  stage: string;
  framework_only: boolean;
  scenario_count: number;
  running_scenario_count: number;
  supported_types: DisasterType[];
  resource_limits: DisasterResourceLimits;
  approved_ai_tools: string[];
}

export interface DisasterAIQueryResponse {
  tool_called: string;
  used_ollama: boolean;
  summary: string;
  provenance: DisasterProvenanceType;
  tool_result: Record<string, unknown>;
}
