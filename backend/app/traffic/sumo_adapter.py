"""Optional SUMO runtime adapter (never downloads or installs SUMO automatically)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from app.schemas.traffic import SumoAvailability

# Ensure repo root is importable for shared SimulationAdapter interface.
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from simulation.shared.interfaces import (  # noqa: E402
    SimulationAdapter,
    SimulationConfig,
    SimulationDomain,
    SimulationRunState,
    SimulationSnapshot,
)


def detect_sumo_availability() -> SumoAvailability:
    """Detect whether SUMO binaries (sumo, sumo-gui, netconvert) exist on PATH."""
    sumo_bin = shutil.which("sumo")
    sumo_gui_bin = shutil.which("sumo-gui")
    netconvert_bin = shutil.which("netconvert")
    available = bool(sumo_bin and netconvert_bin)
    if available:
        msg = "SUMO runtime detected (native engine remains default until TraCI config is selected)."
    else:
        missing = [
            name
            for name, path in (
                ("sumo", sumo_bin),
                ("sumo-gui", sumo_gui_bin),
                ("netconvert", netconvert_bin),
            )
            if not path
        ]
        msg = (
            f"SUMO not installed (missing: {', '.join(missing)}). "
            "Using TERRAIN native deterministic traffic simulation engine."
        )
    return SumoAvailability(
        available=available,
        sumo_path=sumo_bin,
        sumo_gui_path=sumo_gui_bin,
        netconvert_path=netconvert_bin,
        message=msg,
    )


class SumoTrafficAdapter(SimulationAdapter):
    """Contract-compliant placeholder for optional future SUMO/TraCI execution."""

    def __init__(self) -> None:
        self._scenario_id = "sumo-unavailable"
        self._state = SimulationRunState.NOT_IMPLEMENTED

    @property
    def domain(self) -> SimulationDomain:
        return SimulationDomain.TRAFFIC

    @property
    def engine_name(self) -> str:
        return "SUMO (Optional TraCI)"

    def check_availability(self) -> tuple[bool, str]:
        info = detect_sumo_availability()
        return info.available, info.message

    def prepare(self, config: SimulationConfig) -> None:
        ok, msg = self.check_availability()
        if not ok:
            raise RuntimeError(msg)
        self._scenario_id = config.scenario_id
        self._state = SimulationRunState.PREPARING

    def step(self) -> SimulationSnapshot:
        return SimulationSnapshot(
            scenario_id=self._scenario_id,
            simulation_time_s=0.0,
            state=self._state,
            metrics={"engine": "sumo"},
        )

    def stop(self) -> None:
        self._state = SimulationRunState.IDLE
