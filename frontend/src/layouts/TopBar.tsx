import { BarChart3, MapPin, Search } from "lucide-react";
import type { LocationResult } from "@/types/geography";

export type ActiveMainView = "geography" | "simulation" | "analytics" | "settings";

interface TopBarProps {
  activeView: ActiveMainView;
  activeLocation: LocationResult | null;
  onSelectView: (view: ActiveMainView) => void;
  onChangeLocation: () => void;
}

export function TopBar({
  activeView,
  activeLocation,
  onSelectView,
  onChangeLocation,
}: TopBarProps) {
  const locationLabel = activeLocation
    ? [activeLocation.name, activeLocation.country].filter(Boolean).join(", ")
    : "No city selected";

  return (
    <header className="topbar">
      <div className="brand">
        <img src="/terrain-logo.svg" width={24} height={24} alt="" />
        <span className="brand-wordmark" title="Intelligent Planetary Systems">TERRAIN</span>
      </div>

      <div className="location-bar">
        <div className="location-pill" title={activeLocation?.display_name ?? "No city selected"}>
          <MapPin size={13} color="var(--accent)" />
          <span className="location-pill-text">{locationLabel}</span>
        </div>
        <button type="button" className="btn" aria-label="Change Location" title="Search city or location" onClick={onChangeLocation}>
          <Search size={13} />
          <span>Search</span>
        </button>
      </div>

      <nav className="topbar-nav" aria-label="Primary views">
        <button
          type="button"
          className={`topbar-tab ${activeView === "analytics" ? "active" : ""}`}
          onClick={() => onSelectView(activeView === "analytics" ? "geography" : "analytics")}
          aria-label="Analytics"
          title="Analytics"
        >
          <BarChart3 size={14} />
          <span>Analytics</span>
        </button>
      </nav>
    </header>
  );
}
