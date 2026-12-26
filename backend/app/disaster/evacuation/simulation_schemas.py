"""Step 6.5.4: strict request models and limits for the evacuation simulation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_SIM_VEHICLES = 5_000
MAX_SIM_ROUTE_SEGMENTS = 500_000
MAX_SIM_SESSIONS = 8
MAX_STEPS_PER_REQUEST = 3_600
VEHICLE_SPACE_M = 7.5  # ESTIMATED road length one queued vehicle occupies, per lane
EVENT_BUFFER_LIMIT = 20_000

SimulationStatus = Literal["configured", "running", "paused", "completed", "stopped", "stale"]


class SimulationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    timestep_s: float = Field(default=1.0, ge=0.1, le=30.0, allow_inf_nan=False)
    seed: int = Field(default=42, ge=0, le=2**31 - 1)
    max_duration_s: float = Field(default=14_400.0, ge=1.0, le=86_400.0, allow_inf_nan=False)
    max_vehicles: int = Field(default=2_000, ge=1, le=MAX_SIM_VEHICLES)
    max_events: int = Field(default=5_000, ge=10, le=EVENT_BUFFER_LIMIT)


class SimulationStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    steps: int = Field(default=1, ge=1, le=MAX_STEPS_PER_REQUEST)
    max_computation_ms: float = Field(default=2_000.0, gt=0.0, le=10_000.0, allow_inf_nan=False)
