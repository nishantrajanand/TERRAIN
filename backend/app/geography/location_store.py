"""Local-first JSON persistence for the user's selected location and recent history."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from app.schemas.geography import ActiveLocationState, CameraState, LocationResult

logger = logging.getLogger("mirror.geography.location_store")
MAX_RECENT_LOCATIONS = 8


class LocationStore:
    """Persists active & recent locations locally without requiring PostgreSQL."""

    def __init__(self, state_file: str | Path) -> None:
        self._state_file = Path(state_file)

    def load(self) -> ActiveLocationState:
        if not self._state_file.is_file():
            return ActiveLocationState()
        try:
            raw = json.loads(self._state_file.read_text(encoding="utf-8"))
            return ActiveLocationState.model_validate(raw)
        except Exception as exc:
            logger.warning("Could not read location state from %s: %s", self._state_file, exc)
            return ActiveLocationState()

    def save(self, location: LocationResult, camera: CameraState | None = None) -> ActiveLocationState:
        current = self.load()
        deduped_recent = [loc for loc in current.recent_locations if loc.id != location.id]
        recent = [location, *deduped_recent][:MAX_RECENT_LOCATIONS]

        new_state = ActiveLocationState(
            location=location,
            camera=camera,
            selected_at=datetime.now(timezone.utc),
            recent_locations=recent,
        )
        self._write(new_state)
        return new_state

    def clear_active(self) -> ActiveLocationState:
        current = self.load()
        new_state = ActiveLocationState(
            location=None,
            camera=None,
            selected_at=None,
            recent_locations=current.recent_locations,
        )
        self._write(new_state)
        return new_state

    def _write(self, state: ActiveLocationState) -> None:
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_file.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(state.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(self._state_file)
