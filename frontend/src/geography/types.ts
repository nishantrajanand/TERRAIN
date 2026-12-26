export type ViewerState = "awaiting_location" | "loading" | "ready" | "error";

export interface GeographySourceConfig {
  osmTileUrl: string | null;
  osmAttribution: string;
  satelliteTileUrl: string | null;
  satelliteAttribution: string | null;
  terrainUrl: string | null;
  google3DTilesEnabled: boolean;
  defaultCrsEpsg: number;
  dataConfigured: boolean;
  sourceLabel: string;
}
