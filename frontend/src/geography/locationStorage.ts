import type {
  ActiveLocationState,
  CameraState,
  LocationResult,
} from "@/types/geography";

const STORAGE_KEY = "mirror.active_location.v1";

export function readLocalLocationState(): ActiveLocationState {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) {
      return {
        location: null,
        camera: null,
        selected_at: null,
        recent_locations: [],
      };
    }
    const parsed = JSON.parse(raw) as Partial<ActiveLocationState>;
    return {
      location: parsed.location ?? null,
      camera: parsed.camera ?? null,
      selected_at: parsed.selected_at ?? null,
      recent_locations: Array.isArray(parsed.recent_locations)
        ? parsed.recent_locations.slice(0, 8)
        : [],
    };
  } catch {
    return {
      location: null,
      camera: null,
      selected_at: null,
      recent_locations: [],
    };
  }
}

export function writeLocalLocationState(state: ActiveLocationState): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore storage quota errors in restricted browser contexts.
  }
}

export function updateLocalLocation(
  location: LocationResult,
  camera: CameraState | null,
): ActiveLocationState {
  const current = readLocalLocationState();
  const deduped = current.recent_locations.filter((r) => r.id !== location.id);
  const next: ActiveLocationState = {
    location,
    camera,
    selected_at: new Date().toISOString(),
    recent_locations: [location, ...deduped].slice(0, 8),
  };
  writeLocalLocationState(next);
  return next;
}

export function clearLocalLocation(): ActiveLocationState {
  const current = readLocalLocationState();
  const next: ActiveLocationState = {
    location: null,
    camera: null,
    selected_at: null,
    recent_locations: current.recent_locations,
  };
  writeLocalLocationState(next);
  return next;
}
