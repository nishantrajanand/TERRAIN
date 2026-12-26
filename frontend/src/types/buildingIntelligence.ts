export type ConfidenceStatus = "VERIFIED" | "DERIVED" | "ESTIMATED" | "UNAVAILABLE";

export type BuildingClassification =
  | "residential"
  | "commercial"
  | "industrial"
  | "institutional"
  | "educational"
  | "healthcare"
  | "government"
  | "mixed_use"
  | "other"
  | "unknown";

export type IdentifierScheme =
  | "osm"
  | "overture_gers"
  | "provider_feature"
  | "openfreemap_tile"
  | "session_temporary";

export type RelationshipType = "directly_connected" | "nearby" | "unavailable";

export interface PropertyProvenance {
  value: unknown;
  unit?: string | null;
  source: string;
  status: ConfidenceStatus;
  note?: string | null;
}

export interface SourceIdentifier {
  scheme: IdentifierScheme;
  value: string;
  label: string;
  stable: boolean;
}

export interface InfrastructureRelation {
  id: string;
  osm_id?: number | null;
  layer: "roads" | "railways" | "bridges" | "tunnels" | "water" | "parks" | "facilities";
  category?: string | null;
  name?: string | null;
  distance_m: number;
  relationship: RelationshipType;
  relationship_reason: string;
  source: string;
  center: [number, number];
}

export interface BuildingIntelligenceRecord {
  building_id: string;
  id_scheme: IdentifierScheme;
  id_is_stable: boolean;
  name: string | null;
  address: string | null;
  coordinates: [number, number];
  building_type: string | null;
  building_subtype: string | null;
  classification: BuildingClassification;
  classification_inferred: boolean;
  classification_evidence: string | null;
  height_m: number | null;
  floors: number | null;
  min_height_m: number | null;
  ground_elevation_m: number | null;
  footprint_area_m2: number | null;
  roof_shape: string | null;
  roof_material: string | null;
  roof_colour: string | null;
  provider: string;
  source_attribution: string;
  source_identifiers: SourceIdentifier[];
  provenance: Record<string, PropertyProvenance>;
  raw_tags: Record<string, unknown>;
  nearby_infrastructure: InfrastructureRelation[];
  data_availability_summary: string;
  last_updated_at?: string | null;
}

export interface BuildingSearchResult {
  building_id: string;
  raw_id: string;
  id_is_stable: boolean;
  id_scheme: IdentifierScheme;
  name: string | null;
  classification: BuildingClassification;
  coordinates: [number, number];
  height_m: number | null;
  height_status: ConfidenceStatus;
  match_reason: string;
  provider: string;
}

export const BUILDING_CLASSIFICATION_LABELS: Record<BuildingClassification, string> = {
  residential: "Residential",
  commercial: "Commercial",
  industrial: "Industrial",
  institutional: "Institutional",
  educational: "Educational",
  healthcare: "Healthcare",
  government: "Government",
  mixed_use: "Mixed Use",
  other: "Other",
  unknown: "Unknown",
};
