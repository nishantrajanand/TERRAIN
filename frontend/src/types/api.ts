export type ComponentState = "ok" | "degraded" | "unavailable" | "not_configured";

export interface ErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown>;
    request_id?: string | null;
  };
}

export interface DatabaseHealth {
  status: ComponentState;
  configured: boolean;
  connected: boolean;
  target: string | null;
  postgis_available: boolean;
  postgis_version: string | null;
  message: string;
}

export interface OllamaHealthSummary {
  status: ComponentState;
  enabled: boolean;
  reachable: boolean;
  base_url: string;
  selected_model: string;
  model_available: boolean;
  message: string;
}

export interface GeographyConfigSummary {
  default_crs_epsg: number;
  tile_source_configured: boolean;
  tile_source_type: string;
  osm_attribution: string;
}

export interface HealthResponse {
  status: ComponentState;
  app_name: string;
  version: string;
  environment: string;
  timestamp: string;
  database: DatabaseHealth;
  ollama: OllamaHealthSummary;
  geography: GeographyConfigSummary;
}

export interface InstalledModel {
  name: string;
  size_bytes: number | null;
  parameter_size: string | null;
  quantization_level: string | null;
  family: string | null;
  modified_at: string | null;
}

export interface ModelPolicy {
  primary_model: string;
  fallback_model: string;
  embedding_model: string;
  context_length: number;
  max_loaded_llms: number;
  keep_alive: string;
  auto_download_enabled: boolean;
  cloud_ai_required: boolean;
}

export interface AIStatusResponse {
  status: ComponentState;
  enabled: boolean;
  reachable: boolean;
  base_url: string;
  ollama_version: string | null;
  selected_model: string;
  model_available: boolean;
  fallback_model_available: boolean;
  embedding_model_available: boolean;
  installed_models: InstalledModel[];
  policy: ModelPolicy;
  permissions: Record<string, boolean>;
  message: string;
}

export interface AITestResponse {
  ok: boolean;
  status: ComponentState;
  reachable: boolean;
  base_url: string;
  checked_model: string;
  model_available: boolean;
  latency_ms: number | null;
  ollama_version: string | null;
  message: string;
}

export interface ChatMessage {
  role: "system" | "user" | "assistant";
  content: string;
}

export interface AIChatResponse {
  model: string;
  message: ChatMessage;
  done_reason: string | null;
  context_length: number;
  eval_duration_ms: number | null;
  prompt_eval_count: number | null;
  eval_count: number | null;
}

export interface ProjectRead {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  crs_epsg: number;
  min_lon: number | null;
  min_lat: number | null;
  max_lon: number | null;
  max_lat: number | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectListResponse {
  projects: ProjectRead[];
  database_connected: boolean;
  message: string;
}
