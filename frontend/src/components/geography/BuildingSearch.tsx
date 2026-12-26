import { useMemo, useState } from "react";
import { Building2, Search, X } from "lucide-react";
import { searchLoadedBuildings } from "@/geography/buildingIntelligence";
import {
  BUILDING_CLASSIFICATION_LABELS,
  type BuildingClassification,
  type BuildingSearchResult,
} from "@/types/buildingIntelligence";
import type { BuildingFeature } from "@/types/geography";

interface BuildingSearchProps {
  buildings: BuildingFeature[];
  activeProviderLabel: string;
  externalTilesetActive: boolean;
  layerPanelOpen: boolean;
  onSelectBuilding: (result: BuildingSearchResult) => void;
}

const CLASS_OPTIONS: ("all" | BuildingClassification)[] = [
  "all",
  "residential",
  "commercial",
  "industrial",
  "institutional",
  "educational",
  "healthcare",
  "government",
  "mixed_use",
  "unknown",
];

export function BuildingSearch({
  buildings,
  activeProviderLabel,
  externalTilesetActive,
  layerPanelOpen,
  onSelectBuilding,
}: BuildingSearchProps) {
  const [query, setQuery] = useState("");
  const [classification, setClassification] = useState<"all" | BuildingClassification>("all");
  const [open, setOpen] = useState(false);

  const searchOut = useMemo(() => {
    if (!open && !query.trim() && classification === "all") {
      return { results: [] as BuildingSearchResult[], total: 0 };
    }
    return searchLoadedBuildings(buildings, {
      query,
      classification: classification === "all" ? null : classification,
      provider: externalTilesetActive ? "OpenFreeMap Global 3D" : activeProviderLabel,
      limit: 12,
    });
  }, [buildings, query, classification, open, activeProviderLabel, externalTilesetActive]);

  return (
    <div
      className={`building-search ${layerPanelOpen ? "bs-layers-open" : "bs-layers-closed"}`}
      aria-label="Building search in loaded area"
    >
      <div className="building-search-bar">
        <Search size={12} color="var(--text-muted)" style={{ flexShrink: 0 }} />
        <input
          type="text"
          value={query}
          onFocus={() => setOpen(true)}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          placeholder="Search buildings (name, ID, type)…"
          aria-label="Search buildings in loaded area"
          className="building-search-input"
        />
        {(query || open) && (
          <button
            type="button"
            className="btn btn-ghost"
            style={{ height: 18, padding: "0 2px" }}
            aria-label="Close building search"
            onClick={() => {
              setQuery("");
              setClassification("all");
              setOpen(false);
            }}
          >
            <X size={12} />
          </button>
        )}
      </div>

      {open && (
        <div className="building-search-popover">
          <div className="building-search-meta">
            <span>Scope: loaded area ({buildings.length})</span>
            <select
              aria-label="Filter building classification"
              value={classification}
              onChange={(e) => setClassification(e.target.value as "all" | BuildingClassification)}
              className="building-search-select"
            >
              {CLASS_OPTIONS.map((c) => (
                <option key={c} value={c}>
                  {c === "all" ? "All types" : BUILDING_CLASSIFICATION_LABELS[c]}
                </option>
              ))}
            </select>
          </div>

          {externalTilesetActive && (
            <div className="building-search-note">
              External 3D Tiles active ({activeProviderLabel}). Results index OpenFreeMap metadata footprints in view and fly to their coordinates without selecting Re:Earth tiles directly.
            </div>
          )}

          {searchOut.results.length === 0 ? (
            <div className="building-search-empty">
              {buildings.length === 0
                ? "No buildings are loaded in the current viewport."
                : `No buildings match${query.trim() ? ` "${query.trim()}"` : ""} in the currently loaded area.`}
            </div>
          ) : (
            <div className="building-search-list" role="listbox" aria-label="Building search results">
              {searchOut.results.map((r) => (
                <button
                  key={`${r.building_id}:${r.raw_id}`}
                  type="button"
                  role="option"
                  className="building-search-item"
                  onClick={() => {
                    onSelectBuilding(r);
                    setOpen(false);
                  }}
                >
                  <Building2 size={12} color="var(--accent)" style={{ flexShrink: 0, marginTop: 2 }} />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="building-search-item-title">
                      {r.name ?? r.building_id}
                    </div>
                    <div className="building-search-item-sub">
                      {BUILDING_CLASSIFICATION_LABELS[r.classification]}
                      {r.height_m !== null ? ` · ${r.height_m} m (${r.height_status})` : ""}
                      {` · ${r.match_reason}`}
                    </div>
                  </div>
                </button>
              ))}
              {searchOut.total > searchOut.results.length && (
                <div className="building-search-more">
                  Showing {searchOut.results.length} of {searchOut.total} matches in loaded area.
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
