"""Strict finite state machine for disaster scenario lifecycle transitions."""

from __future__ import annotations

from app.schemas.disaster import ScenarioLifecycleStatus


class InvalidTransitionError(ValueError):
    """Raised when an operation is illegal for the scenario's current lifecycle status."""


ALLOWED_TRANSITIONS: dict[ScenarioLifecycleStatus, frozenset[ScenarioLifecycleStatus]] = {
    "draft": frozenset({"configured", "validated", "stopped"}),
    "configured": frozenset({"configured", "validated", "stopped"}),
    "validated": frozenset({"configured", "validated", "running", "paused", "stopped"}),
    "running": frozenset({"paused", "stopped", "completed", "error"}),
    "paused": frozenset({"running", "paused", "completed", "stopped", "validated"}),
    "completed": frozenset({"validated", "stopped"}),
    "stopped": frozenset({"configured", "validated"}),
    "error": frozenset({"configured", "validated", "stopped"}),
}


def ensure_transition(current: ScenarioLifecycleStatus, target: ScenarioLifecycleStatus) -> None:
    """Raise InvalidTransitionError if moving from current -> target is disallowed."""
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidTransitionError(
            f"Invalid lifecycle transition from '{current}' to '{target}'. "
            f"Allowed targets: {sorted(allowed)}."
        )
