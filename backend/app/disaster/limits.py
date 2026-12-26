"""Hardware-aware resource limits for Step 6.1 Disaster Simulation Foundation."""

from __future__ import annotations

from app.core.config import Settings
from app.schemas.disaster import DisasterResourceLimits


def get_resource_limits(settings: Settings) -> DisasterResourceLimits:
    """Return validated CPU-first limits sized for 16 GB RAM / RTX 5060 Laptop 8 GB."""
    return DisasterResourceLimits(
        max_duration_s=settings.disaster_max_duration_s,
        max_area_km2=settings.disaster_max_area_km2,
        max_objects=settings.disaster_max_objects,
        max_concurrent_scenarios=settings.disaster_max_concurrent_scenarios,
        max_event_history=settings.disaster_max_event_history,
        max_update_hz=settings.disaster_max_update_hz,
        min_time_step_s=settings.disaster_min_time_step_s,
        max_time_step_s=settings.disaster_max_time_step_s,
        execution_mode="cpu_first",
    )
