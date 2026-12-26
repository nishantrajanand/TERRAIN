"""Abstract interfaces for future simulation engines (SUMO, flood, energy, etc.).

No simulations are implemented in Step 0. This module defines the boundary
contract so backend services and UI timelines can integrate cleanly later.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SimulationDomain(str, Enum):
    TRAFFIC = "traffic"
    ENVIRONMENT = "environment"
    DISASTER = "disaster"
    ENERGY = "energy"
    URBAN_PLANNING = "urban_planning"


class SimulationRunState(str, Enum):
    NOT_IMPLEMENTED = "not_implemented"
    IDLE = "idle"
    PREPARING = "preparing"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class SimulationConfig:
    scenario_id: str
    domain: SimulationDomain
    start_time_s: float = 0.0
    end_time_s: float = 3600.0
    step_size_s: float = 1.0
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SimulationSnapshot:
    scenario_id: str
    simulation_time_s: float
    state: SimulationRunState
    metrics: dict[str, float | int | str] = field(default_factory=dict)


class SimulationAdapter(ABC):
    """Contract that future simulation backends (e.g., SUMO via TraCI) must implement."""

    @property
    @abstractmethod
    def domain(self) -> SimulationDomain:
        """Simulation domain identifier."""

    @property
    @abstractmethod
    def engine_name(self) -> str:
        """Human-readable name of the underlying simulation engine."""

    @abstractmethod
    def check_availability(self) -> tuple[bool, str]:
        """Return whether the engine runtime is installed and ready."""

    @abstractmethod
    def prepare(self, config: SimulationConfig) -> None:
        """Validate inputs and initialize simulation state."""

    @abstractmethod
    def step(self) -> SimulationSnapshot:
        """Advance the simulation by one configured time step."""

    @abstractmethod
    def stop(self) -> None:
        """Terminate execution and release resources cleanly."""
