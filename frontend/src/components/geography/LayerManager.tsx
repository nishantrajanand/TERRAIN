import { useState } from "react";
import { ChevronDown, ChevronRight, Eye, EyeOff, Filter, Layers, X } from "lucide-react";
import {
  BUILDING_CATEGORY_LABELS,
  getBuildingColorCss,
} from "@/geography/config";
import type {
  CategoryFilterState,
  DataOrigin,
  LayerId,
  LayerUIState,
} from "@/types/geography";

interface LayerManagerProps {
  layers: LayerUIState[];
  isOpen: boolean;
  dataOrigin: DataOrigin | null;
  buildingCounts: Record<string, number>;
  infraCounts: Record<string, number>;
  filters: CategoryFilterState;
  onToggleOpen: () => void;
  onToggleLayer: (id: LayerId) => void;
  onToggleBuildingCategory: (category: string) => void;
  onToggleInfraCategory: (category: string) => void;
  onClearFilters: () => void;
}

function statusDotClass(status: LayerUIState["status"]): string {
  switch (status) {
    case "ready":
      return "layer-dot ok";
    case "loading":
      return "layer-dot loading";
    case "error":
    case "unavailable":
      return "layer-dot err";
    default:
      return "layer-dot off";
  }
}

const ORIGIN_BADGE_LABELS: Record<DataOrigin, string> = {
  live: "LIVE OSM",
  cache: "CACHED",
  stale_cache: "STALE CACHE",
  database: "POSTGIS",
};

export function LayerManager({
  layers,
  isOpen,
  dataOrigin,
  buildingCounts,
  infraCounts,
  filters,
  onToggleOpen,
  onToggleLayer,
  onToggleBuildingCategory,
  onToggleInfraCategory,
  onClearFilters,
}: LayerManagerProps) {
  const [filtersOpen, setFiltersOpen] = useState(false);

  const buildingCategories = Object.entries(buildingCounts).sort((a, b) => b[1] - a[1]);
  const infraCategories = Object.entries(infraCounts).sort((a, b) => b[1] - a[1]);
  const hasFilters =
    filters.buildingCategories.length > 0 || filters.infraCategories.length > 0;

  if (!isOpen) {
    return (
      <button
        type="button"
        className="map-overlay-toggle"
        onClick={onToggleOpen}
        aria-label="Open layer manager"
      >
        <Layers size={13} />
        <span>Layers</span>
        {hasFilters && <span className="filter-dot-indicator" />}
      </button>
    );
  }

  return (
    <div className="layer-manager" aria-label="Map layer manager">
      <div className="layer-manager-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Layers size={13} />
          <span>Map Layers</span>
          {dataOrigin && (
            <span
              className={`origin-chip ${dataOrigin === "stale_cache" ? "stale" : ""}`}
            >
              {ORIGIN_BADGE_LABELS[dataOrigin]}
            </span>
          )}
        </div>
        <button
          type="button"
          className="btn btn-ghost"
          style={{ height: 20, padding: "0 4px" }}
          onClick={onToggleOpen}
          aria-label="Close layer manager"
        >
          <X size={13} />
        </button>
      </div>

      <div className="layer-manager-list">
        {layers.map((layer) => {
          const canToggle = layer.status !== "unavailable";
          return (
            <div key={layer.id} className="layer-row">
              <button
                type="button"
                className="layer-toggle-btn"
                onClick={() => onToggleLayer(layer.id)}
                disabled={!canToggle}
                title={layer.note ?? `${layer.source} (${layer.status})`}
                aria-label={`Toggle ${layer.label}`}
                aria-pressed={layer.visible}
              >
                {layer.visible && canToggle ? (
                  <Eye size={13} color="var(--accent)" />
                ) : (
                  <EyeOff size={13} color="var(--text-muted)" />
                )}
                <span className="layer-label">{layer.label}</span>
              </button>

              <div className="layer-meta">
                {layer.id !== "imagery" && layer.id !== "terrain" && (
                  <span className="mono layer-count">
                    {layer.status === "loading"
                      ? "…"
                      : layer.countLabel ?? layer.featureCount}
                  </span>
                )}
                <span className={statusDotClass(layer.status)} title={layer.status} />
              </div>
            </div>
          );
        })}
      </div>

      {(buildingCategories.length > 0 || infraCategories.length > 0) && (
        <div className="layer-filter-section">
          <div className="layer-filter-header">
            <button
              type="button"
              className="layer-filter-toggle"
              onClick={() => setFiltersOpen((o) => !o)}
              aria-expanded={filtersOpen}
            >
              {filtersOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              <Filter size={11} />
              <span>Category Filters</span>
              {hasFilters && (
                <span className="mono" style={{ color: "var(--accent)", fontSize: 9.5 }}>
                  ({filters.buildingCategories.length + filters.infraCategories.length})
                </span>
              )}
            </button>
            {hasFilters && (
              <button
                type="button"
                className="btn btn-ghost"
                style={{ height: 18, padding: "0 4px", fontSize: 10 }}
                onClick={onClearFilters}
              >
                All
              </button>
            )}
          </div>

          {filtersOpen && (
            <div className="layer-filter-body">
              {buildingCategories.length > 0 && (
                <div>
                  <div className="filter-group-label">Buildings</div>
                  <div className="filter-chip-list">
                    {buildingCategories.map(([cat, count]) => {
                      const active = filters.buildingCategories.includes(cat);
                      return (
                        <button
                          key={cat}
                          type="button"
                          className={`filter-chip ${active ? "active" : ""}`}
                          onClick={() => onToggleBuildingCategory(cat)}
                          aria-pressed={active}
                        >
                          <span
                            className="filter-swatch"
                            style={{ background: getBuildingColorCss(cat) }}
                          />
                          <span>{BUILDING_CATEGORY_LABELS[cat] ?? cat}</span>
                          <span className="mono filter-count">{count}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {infraCategories.length > 0 && (
                <div style={{ marginTop: buildingCategories.length > 0 ? 8 : 0 }}>
                  <div className="filter-group-label">Infrastructure</div>
                  <div className="filter-chip-list">
                    {infraCategories.map(([cat, count]) => {
                      const active = filters.infraCategories.includes(cat);
                      return (
                        <button
                          key={cat}
                          type="button"
                          className={`filter-chip ${active ? "active" : ""}`}
                          onClick={() => onToggleInfraCategory(cat)}
                          aria-pressed={active}
                        >
                          <span>{cat.replace(/_/g, " ")}</span>
                          <span className="mono filter-count">{count}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      <div className="layer-manager-footer">
        <span className="legend-item">
          <span className="layer-dot ok" /> Ready
        </span>
        <span className="legend-item">
          <span className="layer-dot off" /> Empty
        </span>
        <span className="legend-item">
          <span className="layer-dot err" /> Offline/N/A
        </span>
      </div>
    </div>
  );
}
