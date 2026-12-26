import { useEffect, useRef, useState, type FormEvent } from "react";
import { Clock, Globe, MapPin, Search, X } from "lucide-react";
import { ApiError } from "@/services/apiClient";
import { searchLocations } from "@/services/geographyService";
import type { LocationResult } from "@/types/geography";

interface LocationSearchModalProps {
  isOpen: boolean;
  isFirstLaunch: boolean;
  recentLocations: LocationResult[];
  onSelectLocation: (location: LocationResult) => void;
  onClose?: () => void;
}

function formatSearchError(err: unknown): string {
  if (err instanceof ApiError) {
    switch (err.code) {
      case "backend_unavailable":
        return "Backend unavailable: could not connect to the TERRAIN API server. Make sure FastAPI is running on port 8000.";
      case "geocoding_unavailable":
        return "Nominatim unreachable: the OpenStreetMap geocoding service could not be reached. Check internet connectivity and retry.";
      case "geocoding_timeout":
      case "request_timeout":
        return "Request timed out while searching for locations. Please try again.";
      case "geocoding_rate_limited":
        return "Rate limit reached for OpenStreetMap Nominatim. Wait a moment and search again.";
      case "geocoding_invalid_response":
      case "invalid_response":
        return "Invalid response received from the location search service. Please retry.";
      default:
        return err.message || "Location search failed. Please retry.";
    }
  }
  if (err instanceof Error && /failed to fetch/i.test(err.message)) {
    return "Backend unavailable: could not connect to the TERRAIN API server. Make sure FastAPI is running on port 8000.";
  }
  return err instanceof Error
    ? err.message
    : "Location search failed. Check backend and internet connectivity.";
}

const searchCache = new Map<string, LocationResult[]>();

const EXAMPLE_PLACES = [
  "Nashik, India",
  "Pune, India",
  "Mumbai, India",
  "London, United Kingdom",
  "New York, United States",
];

export function LocationSearchModal({
  isOpen,
  isFirstLaunch,
  recentLocations,
  onSelectLocation,
  onClose,
}: LocationSearchModalProps) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<LocationResult[]>([]);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState<string | null>(null);
  const [cachedHit, setCachedHit] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const requestSeqRef = useRef(0);

  useEffect(() => {
    if (isOpen) {
      setTimeout(() => inputRef.current?.focus(), 40);
    } else {
      setError(null);
      setStatusNote(null);
    }
  }, [isOpen]);

  // Debounced geocoding search (respects Nominatim usage policy).
  useEffect(() => {
    if (!isOpen) return;
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setResults([]);
      setSearching(false);
      setError(null);
      setStatusNote(null);
      setCachedHit(false);
      return;
    }

    const key = trimmed.toLowerCase();
    const localCached = searchCache.get(key);
    if (localCached) {
      setResults(localCached);
      setSearching(false);
      setError(null);
      setCachedHit(true);
      setStatusNote(
        localCached.length === 0
          ? `No matching locations found for "${trimmed}".`
          : localCached.length > 1
            ? `${localCached.length} matching places found — select the intended location.`
            : null,
      );
      return;
    }

    const mySeq = ++requestSeqRef.current;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setSearching(true);
      setError(null);
      setStatusNote(null);
      setCachedHit(false);
      try {
        const res = await searchLocations(trimmed, {
          limit: 6,
          signal: controller.signal,
        });
        if (controller.signal.aborted || mySeq !== requestSeqRef.current) return;
        if (res.results.length > 0) {
          searchCache.set(key, res.results);
        }
        setResults(res.results);
        setCachedHit(res.cached);
        setStatusNote(
          res.results.length === 0 || res.ambiguous ? res.message : null,
        );
      } catch (err) {
        if (controller.signal.aborted || mySeq !== requestSeqRef.current) return;
        console.warn("[TERRAIN] Location search failed:", err);
        setResults([]);
        setError(formatSearchError(err));
      } finally {
        if (!controller.signal.aborted && mySeq === requestSeqRef.current) {
          setSearching(false);
        }
      }
    }, 450);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [isOpen, query]);

  if (!isOpen) return null;

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (results.length === 1) {
      onSelectLocation(results[0]);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Select geographical location">
      <div className="location-modal">
        <div className="location-modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Globe size={18} color="var(--accent)" />
            <div>
              <h2 className="location-modal-title">
                {isFirstLaunch ? "Select a Geographical Location" : "Change Location"}
              </h2>
              <p className="location-modal-subtitle">
                Search any city, town, or geographical area worldwide. TERRAIN loads real OpenStreetMap data progressively around your selection.
              </p>
            </div>
          </div>
          {!isFirstLaunch && onClose && (
            <button
              type="button"
              className="btn btn-ghost"
              onClick={onClose}
              aria-label="Close location picker"
            >
              <X size={15} />
            </button>
          )}
        </div>

        <form onSubmit={handleSubmit} className="location-search-bar">
          <Search size={15} className="location-search-icon" />
          <input
            ref={inputRef}
            type="text"
            className="location-search-input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search city, town, address, or region (e.g. Nashik, Pune, London)..."
            aria-label="Geographical location search"
          />
          {searching && <span className="location-search-spinner mono">SEARCHING…</span>}
        </form>

        {error && (
          <div className="location-feedback error" role="alert">
            {error}
          </div>
        )}
        {!error && statusNote && (
          <div className="location-feedback" role="status">
            {statusNote} {cachedHit ? "(cached)" : ""}
          </div>
        )}

        <div className="location-results-area">
          {results.length > 0 && (
            <div>
              <div className="inspector-title" style={{ marginBottom: 6 }}>
                Search Results {cachedHit ? "· Cached" : "· Nominatim"}
              </div>
              <div className="location-list">
                {results.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="location-option"
                    onClick={() => onSelectLocation(item)}
                  >
                    <MapPin size={14} color="var(--accent)" style={{ flexShrink: 0, marginTop: 2 }} />
                    <div className="location-option-body">
                      <div className="location-option-name">
                        <span>{item.name}</span>
                        <span className="location-option-type">{item.place_type}</span>
                      </div>
                      <div className="location-option-meta">
                        {[item.region, item.country].filter(Boolean).join(", ") || item.display_name}
                      </div>
                      <div className="location-option-coords mono">
                        {item.lat.toFixed(4)}, {item.lon.toFixed(4)}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {results.length === 0 && query.trim().length < 2 && recentLocations.length > 0 && (
            <div>
              <div className="inspector-title" style={{ marginBottom: 6 }}>
                Recent Locations
              </div>
              <div className="location-list">
                {recentLocations.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className="location-option"
                    onClick={() => onSelectLocation(item)}
                  >
                    <Clock size={14} color="var(--text-muted)" style={{ flexShrink: 0, marginTop: 2 }} />
                    <div className="location-option-body">
                      <div className="location-option-name">
                        <span>{item.name}</span>
                        <span className="location-option-type">{item.country ?? item.place_type}</span>
                      </div>
                      <div className="location-option-coords mono">
                        {item.lat.toFixed(4)}, {item.lon.toFixed(4)}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {results.length === 0 && query.trim().length < 2 && (
            <div style={{ marginTop: recentLocations.length > 0 ? 12 : 0 }}>
              <div className="inspector-title" style={{ marginBottom: 6 }}>
                Quick Search Examples
              </div>
              <div className="location-chips">
                {EXAMPLE_PLACES.map((place) => (
                  <button
                    key={place}
                    type="button"
                    className="btn"
                    onClick={() => setQuery(place)}
                  >
                    {place}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="location-modal-footer">
          <span className="muted-note" style={{ margin: 0 }}>
            Geocoding powered by OpenStreetMap Nominatim (debounced &amp; locally cached). No location is permanently hardcoded.
          </span>
        </div>
      </div>
    </div>
  );
}
