"""Abstract simulation engine interface and framework placeholder engines (Step 6.1).

IMPORTANT: No domain-specific flood, fire, earthquake, or evacuation physics run here.
All four types are registered as deterministic framework placeholders until Steps 6.2-6.5.
"""

from __future__ import annotations

import hashlib
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.schemas.disaster import DisasterScenarioConfig, DisasterScenarioTypeMeta, DisasterType


@dataclass
class EngineRuntimeState:
    sim_time_s: float = 0.0
    step_count: int = 0
    active_objects: int = 0
    rng: random.Random | None = None
    rng_state_digest: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class DisasterSimulationEngine(ABC):
    """Common contract future Step 6.2-6.5 hazard engines will implement."""

    scenario_type: DisasterType
    model_version: str
    framework_only: bool = True

    @abstractmethod
    def get_metadata(self) -> DisasterScenarioTypeMeta: ...

    @abstractmethod
    def validate_parameters(self, config: DisasterScenarioConfig) -> tuple[list[str], list[str]]:
        """Return (errors, warnings)."""

    @abstractmethod
    def initialize(self, config: DisasterScenarioConfig) -> EngineRuntimeState: ...

    @abstractmethod
    def step(self, state: EngineRuntimeState, config: DisasterScenarioConfig) -> tuple[EngineRuntimeState, str]:
        """Advance state by exactly config.time_step_s and return (state, step_message)."""

    @abstractmethod
    def reset(self, config: DisasterScenarioConfig) -> EngineRuntimeState: ...

    @abstractmethod
    def cleanup(self, state: EngineRuntimeState) -> None: ...


def _digest_rng(seed: int, step_count: int, draw: int) -> str:
    raw = f"{seed}:{step_count}:{draw}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


class FrameworkPlaceholderEngine(DisasterSimulationEngine):
    """Deterministic fixed-timestep skeleton emitting zero fake hazard outputs."""

    def __init__(self, meta: DisasterScenarioTypeMeta) -> None:
        self._meta = meta
        self.scenario_type = meta.scenario_type
        self.model_version = meta.model_version
        self.framework_only = True

    def get_metadata(self) -> DisasterScenarioTypeMeta:
        return self._meta

    def validate_parameters(self, config: DisasterScenarioConfig) -> tuple[list[str], list[str]]:
        warnings: list[str] = [
            f"{self.scenario_type} engine is a Step 6.1 framework placeholder — "
            f"physics and propagation are scheduled for {self._meta.planned_step}. "
            "No simulated hazard outputs will be produced."
        ]
        errors: list[str] = []
        if not isinstance(config.parameters, dict):
            errors.append("Scenario 'parameters' must be a JSON object.")
        return errors, warnings

    def initialize(self, config: DisasterScenarioConfig) -> EngineRuntimeState:
        rng = random.Random(config.random_seed)
        return EngineRuntimeState(
            sim_time_s=0.0,
            step_count=0,
            active_objects=0,
            rng=rng,
            rng_state_digest=_digest_rng(config.random_seed, 0, 0),
        )

    def step(self, state: EngineRuntimeState, config: DisasterScenarioConfig) -> tuple[EngineRuntimeState, str]:
        if state.rng is None:
            state.rng = random.Random(config.random_seed)
        next_step = state.step_count + 1
        # Advance PRNG deterministically so identical seeds produce identical digests.
        draw = state.rng.randrange(0, 2**31)
        next_time = min(config.max_duration_s, round(state.sim_time_s + config.time_step_s, 4))
        state.step_count = next_step
        state.sim_time_s = next_time
        state.rng_state_digest = _digest_rng(config.random_seed, next_step, draw)
        state.active_objects = 0
        msg = (
            f"Framework step #{next_step} completed (t={next_time:.1f}s, "
            f"seed={config.random_seed}, digest={state.rng_state_digest}). "
            f"No {self.scenario_type} physics executed (placeholder)."
        )
        return state, msg

    def reset(self, config: DisasterScenarioConfig) -> EngineRuntimeState:
        return self.initialize(config)

    def cleanup(self, state: EngineRuntimeState) -> None:
        state.active_objects = 0
        state.extra.clear()
        state.rng = None


SCENARIO_TYPE_REGISTRY: dict[DisasterType, DisasterScenarioTypeMeta] = {
    "FLOOD": DisasterScenarioTypeMeta(
        scenario_type="FLOOD",
        label="Flood Screening (D8)",
        framework_only=False,
        planned_step="Step 6.2 (Active)",
        model_version="flood-d8-screening-0.2.0",
        description="Terrain-based D8 flood inundation screening using AWS Terrarium DEM and rainfall/water-level assumptions. Not a validated hydrodynamic solver.",
        required_inputs=["terrain_dem", "weather_rainfall", "buildings", "roads"],
        supported_units={"depth": "m", "rainfall": "mm/h", "duration": "s", "area": "km²", "elevation": "m"},
        assumptions=["Simplified constant infiltration loss and D8 steepest-descent routing."],
        limitations=["No storm drains, river hydraulics, culverts, or building-scale flow obstructions."],
    ),
    "FIRE": DisasterScenarioTypeMeta(
        scenario_type="FIRE",
        label="Fire & Heat Screening",
        framework_only=False,
        planned_step="Step 6.3 (Active)",
        model_version="fire-heat-screening-0.3.0",
        description="Deterministic discrete-time screening for urban fire, vegetation fire, and relative heat exposure (0–100 index). Not a validated fire-dynamics forecast.",
        required_inputs=["weather_wind", "buildings", "roads", "vegetation_polygons", "water_polygons"],
        supported_units={"heat_index": "0–100 (relative)", "wind_speed": "km/h", "wind_dir": "deg", "duration": "s", "area": "km²", "moisture": "%"},
        assumptions=["Seeded cellular-automaton spread with USER_DEFINED fuel moisture and optional OSM fuel/barrier classification."],
        limitations=["Does NOT predict flame temperature (°C), radiative flux (kW/m²), structural collapse, or fire-service suppression."],
    ),
    "EARTHQUAKE": DisasterScenarioTypeMeta(
        scenario_type="EARTHQUAKE",
        label="Earthquake Screening",
        framework_only=False,
        planned_step="Step 6.4 (Active)",
        model_version="eq-shaking-screening-0.4.0",
        description="Deterministic distance-decay relative shaking screening (0–100 index) with honest building vulnerability indicators and infrastructure proximity. Not a validated GMPE or structural assessment.",
        required_inputs=["buildings", "roads", "bridges", "railways", "facilities"],
        supported_units={"shaking_index": "0–100 (relative)", "magnitude": "Mw", "depth": "km", "distance": "km", "pga_optional": "g (user-defined)"},
        assumptions=["Configurable distance-decay screening heuristic; missing structural & geological data stay UNAVAILABLE."],
        limitations=["No validated GMPE, soil/Vs30 amplification, fault rupture, liquefaction, collapse, or casualty predictions."],
    ),
    "EVACUATION": DisasterScenarioTypeMeta(
        scenario_type="EVACUATION",
        label="Emergency Evacuation",
        framework_only=True,
        planned_step="Step 6.5",
        model_version="evacuation-placeholder-0.1.0",
        description="Placeholder contract for population routing, road closures, shelters, and traffic coupling.",
        required_inputs=["roads", "traffic_state", "buildings", "hazard_shelters_dataset"],
        supported_units={"agents": "count", "speed": "km/h", "capacity": "persons", "duration": "s", "distance": "km"},
        assumptions=["Framework skeleton only — no agent routing or clearance-time simulation executed."],
        limitations=["Requires Step 6.5 evacuation solver and real shelter/population input datasets."],
    ),
}


def build_engine_registry() -> dict[DisasterType, DisasterSimulationEngine]:
    return {stype: FrameworkPlaceholderEngine(meta) for stype, meta in SCENARIO_TYPE_REGISTRY.items()}
