"""Thread-safe lifecycle manager for Step 6.1 disaster scenarios."""

from __future__ import annotations

import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings
from app.disaster.engine import (
    DisasterSimulationEngine,
    EngineRuntimeState,
    SCENARIO_TYPE_REGISTRY,
    build_engine_registry,
)
from app.disaster.inputs import build_input_refs
from app.disaster.lifecycle import InvalidTransitionError, ensure_transition
from app.disaster.limits import get_resource_limits
from app.schemas.disaster import (
    DisasterEvent,
    DisasterInputDataRef,
    DisasterProvenanceType,
    DisasterScenarioConfig,
    DisasterScenarioCreateRequest,
    DisasterScenarioRecord,
    DisasterScenarioStateResponse,
    DisasterScenarioTypeMeta,
    DisasterScenarioUpdateRequest,
    DisasterStatusResponse,
    DisasterType,
    DisasterValidationResult,
    ScenarioLifecycleStatus,
)

APPROVED_DISASTER_AI_TOOLS = [
    "explain_scenario_config",
    "summarize_input_data",
    "explain_provenance_and_limitations",
    "suggest_validated_parameters",
    "summarize_scenario_events",
]


class ScenarioNotFoundError(KeyError):
    """Raised when a scenario_id does not exist."""


class ResourceLimitError(ValueError):
    """Raised when creating, configuring, or starting a scenario exceeds hardware limits."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class _ManagedScenario:
    record: DisasterScenarioRecord
    runtime: EngineRuntimeState
    events: deque[DisasterEvent]
    next_seq: int = 1
    metadata_warnings: list[str] = field(default_factory=list)


class DisasterScenarioManager:
    """In-memory deterministic scenario registry and state machine (CPU-first)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._limits = get_resource_limits(settings)
        self._engines: dict[DisasterType, DisasterSimulationEngine] = build_engine_registry()
        self._scenarios: dict[str, _ManagedScenario] = {}
        self._lock = threading.RLock()

    def _log(
        self,
        entry: _ManagedScenario,
        event_type: str,
        message: str,
        *,
        provenance: DisasterProvenanceType = "simulated",
        details: dict[str, Any] | None = None,
    ) -> None:
        ev = DisasterEvent(
            seq=entry.next_seq,
            event_type=event_type,
            sim_time_s=entry.record.sim_time_s,
            timestamp=_now_iso(),
            message=message,
            provenance=provenance,
            details=details or {},
        )
        entry.next_seq += 1
        entry.events.append(ev)
        entry.record.event_count = len(entry.events)
        entry.record.updated_at = ev.timestamp

    def _sync_runtime_to_record(self, entry: _ManagedScenario) -> None:
        entry.record.sim_time_s = entry.runtime.sim_time_s
        entry.record.step_count = entry.runtime.step_count
        entry.record.rng_state_digest = entry.runtime.rng_state_digest
        entry.record.active_objects = entry.runtime.active_objects

    def _check_config_limits(
        self,
        area_km2: float,
        config: DisasterScenarioConfig,
        engine: DisasterSimulationEngine,
    ) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        warnings: list[str] = []
        lim = self._limits

        if area_km2 > lim.max_area_km2:
            errors.append(
                f"Bounding box area ({area_km2:.2f} km²) exceeds max_area_km2 ({lim.max_area_km2:.1f} km²)."
            )
        if config.max_duration_s > lim.max_duration_s:
            errors.append(
                f"max_duration_s ({config.max_duration_s}s) exceeds limit ({lim.max_duration_s}s)."
            )
        if config.time_step_s < lim.min_time_step_s or config.time_step_s > lim.max_time_step_s:
            errors.append(
                f"time_step_s ({config.time_step_s}s) must be within "
                f"[{lim.min_time_step_s}s, {lim.max_time_step_s}s]."
            )
        if config.time_step_s > config.max_duration_s:
            errors.append("time_step_s cannot exceed max_duration_s.")
        if config.max_objects > lim.max_objects:
            errors.append(
                f"max_objects ({config.max_objects}) exceeds hardware cap ({lim.max_objects})."
            )
        if config.target_update_hz > lim.max_update_hz:
            errors.append(
                f"target_update_hz ({config.target_update_hz} Hz) exceeds max_update_hz ({lim.max_update_hz} Hz)."
            )

        eng_err, eng_warn = engine.validate_parameters(config)
        errors.extend(eng_err)
        warnings.extend(eng_warn)
        return errors, warnings

    def get_scenario_types(self) -> list[DisasterScenarioTypeMeta]:
        return list(SCENARIO_TYPE_REGISTRY.values())

    def get_status(self) -> DisasterStatusResponse:
        with self._lock:
            running = sum(1 for s in self._scenarios.values() if s.record.status == "running")
            return DisasterStatusResponse(
                scenario_count=len(self._scenarios),
                running_scenario_count=running,
                supported_types=list(SCENARIO_TYPE_REGISTRY.keys()),
                resource_limits=self._limits,
                approved_ai_tools=list(APPROVED_DISASTER_AI_TOOLS),
            )

    def create_scenario(
        self,
        req: DisasterScenarioCreateRequest,
        *,
        traffic_network_built: bool = False,
    ) -> DisasterScenarioRecord:
        engine = self._engines[req.scenario_type]
        meta = engine.get_metadata()
        area = req.bbox.area_km2
        errors, warnings = self._check_config_limits(area, req.config, engine)
        if errors:
            raise ResourceLimitError("; ".join(errors))

        with self._lock:
            scenario_id = f"dis-{req.scenario_type.lower()}-{uuid.uuid4().hex[:8]}"
            center_lat, center_lon = req.bbox.center
            now = _now_iso()
            input_refs = build_input_refs(
                self._settings,
                scenario_type=req.scenario_type,
                location_name=req.location_name,
                center_lat=center_lat,
                center_lon=center_lon,
                traffic_network_built=traffic_network_built,
            )
            runtime = engine.initialize(req.config)
            rec = DisasterScenarioRecord(
                scenario_id=scenario_id,
                scenario_type=req.scenario_type,
                name=req.name.strip(),
                location_name=req.location_name.strip(),
                location_id=req.location_id,
                center_lat=center_lat,
                center_lon=center_lon,
                bbox=req.bbox,
                area_km2=area,
                config_version=req.config_version,
                model_version=meta.model_version,
                framework_only=True,
                status="configured",
                config=req.config,
                input_refs=input_refs,
                provenance="unavailable",
                assumptions=req.assumptions or list(meta.assumptions),
                limitations=req.limitations or list(meta.limitations),
                sim_time_s=0.0,
                step_count=0,
                rng_state_digest=runtime.rng_state_digest,
                active_objects=0,
                event_count=0,
                created_at=now,
                updated_at=now,
            )
            entry = _ManagedScenario(
                record=rec,
                runtime=runtime,
                events=deque(maxlen=self._limits.max_event_history),
                metadata_warnings=warnings,
            )
            self._scenarios[scenario_id] = entry
            self._log(
                entry,
                "scenario_created",
                f"Created {req.scenario_type} scenario '{rec.name}' for {rec.location_name} ({area:.2f} km², seed={req.config.random_seed}).",
                provenance="unavailable",
                details={"framework_only": True, "area_km2": area},
            )
            return rec.model_copy(deep=True)

    def _get_entry(self, scenario_id: str) -> _ManagedScenario:
        entry = self._scenarios.get(scenario_id)
        if entry is None:
            raise ScenarioNotFoundError(f"Scenario '{scenario_id}' not found.")
        return entry

    def list_scenarios(self, *, location_name: str | None = None) -> list[DisasterScenarioRecord]:
        with self._lock:
            items = list(self._scenarios.values())
            if location_name:
                target = location_name.strip().lower()
                items = [e for e in items if e.record.location_name.lower() == target]
            return [e.record.model_copy(deep=True) for e in items]

    def get_scenario(self, scenario_id: str) -> DisasterScenarioRecord:
        with self._lock:
            return self._get_entry(scenario_id).record.model_copy(deep=True)

    def update_scenario(self, scenario_id: str, req: DisasterScenarioUpdateRequest) -> DisasterScenarioRecord:
        with self._lock:
            entry = self._get_entry(scenario_id)
            if entry.record.status == "running":
                raise InvalidTransitionError("Cannot reconfigure a running scenario. Pause or stop it first.")
            engine = self._engines[entry.record.scenario_type]
            next_bbox = req.bbox or entry.record.bbox
            next_cfg = req.config or entry.record.config
            next_area = next_bbox.area_km2
            errors, warnings = self._check_config_limits(next_area, next_cfg, engine)
            if errors:
                raise ResourceLimitError("; ".join(errors))

            ensure_transition(entry.record.status, "configured")
            if req.name is not None:
                entry.record.name = req.name.strip()
            if req.bbox is not None:
                entry.record.bbox = next_bbox
                entry.record.center_lat, entry.record.center_lon = next_bbox.center
                entry.record.area_km2 = next_area
            if req.config is not None:
                entry.record.config = next_cfg
                entry.runtime = engine.reset(next_cfg)
                self._sync_runtime_to_record(entry)
            if req.assumptions is not None:
                entry.record.assumptions = req.assumptions
            if req.limitations is not None:
                entry.record.limitations = req.limitations
            entry.record.status = "configured"
            entry.metadata_warnings = warnings
            self._log(
                entry,
                "scenario_updated",
                f"Updated configuration (area={next_area:.2f} km², dt={next_cfg.time_step_s}s, seed={next_cfg.random_seed}).",
                provenance="unavailable",
            )
            return entry.record.model_copy(deep=True)

    def delete_scenario(self, scenario_id: str) -> None:
        with self._lock:
            entry = self._get_entry(scenario_id)
            engine = self._engines[entry.record.scenario_type]
            engine.cleanup(entry.runtime)
            entry.events.clear()
            del self._scenarios[scenario_id]

    def validate_scenario(self, scenario_id: str) -> DisasterValidationResult:
        with self._lock:
            entry = self._get_entry(scenario_id)
            engine = self._engines[entry.record.scenario_type]
            errors, warnings = self._check_config_limits(entry.record.area_km2, entry.record.config, engine)
            unavailable = [r.label for r in entry.record.input_refs if not r.available]
            if unavailable:
                warnings.append(f"Unavailable datasets (not fabricated): {', '.join(unavailable)}.")

            if not errors:
                if entry.record.status in ("draft", "configured", "validated", "stopped", "error"):
                    ensure_transition(entry.record.status, "validated")
                    entry.record.status = "validated"
                    entry.record.last_error = None
                self._log(
                    entry,
                    "scenario_validated",
                    "Scenario passed configuration and hardware resource-limit validation.",
                    provenance="unavailable",
                    details={"warnings": len(warnings)},
                )
            else:
                entry.record.last_error = "; ".join(errors)

            usage = {
                "area_km2": entry.record.area_km2,
                "max_area_km2": self._limits.max_area_km2,
                "max_duration_s": entry.record.config.max_duration_s,
                "time_step_s": entry.record.config.time_step_s,
                "max_objects": entry.record.config.max_objects,
                "event_count": len(entry.events),
                "max_event_history": self._limits.max_event_history,
            }
            return DisasterValidationResult(
                scenario_id=scenario_id,
                valid=len(errors) == 0,
                status=entry.record.status,
                errors=errors,
                warnings=warnings,
                resource_usage=usage,
                input_refs=list(entry.record.input_refs),
            )

    def start(self, scenario_id: str) -> DisasterScenarioRecord:
        with self._lock:
            entry = self._get_entry(scenario_id)
            ensure_transition(entry.record.status, "running")
            running_count = sum(1 for s in self._scenarios.values() if s.record.status == "running")
            if running_count >= self._limits.max_concurrent_scenarios:
                raise ResourceLimitError(
                    f"Maximum concurrent running scenarios ({self._limits.max_concurrent_scenarios}) reached."
                )
            entry.record.status = "running"
            self._log(
                entry,
                "scenario_started",
                f"Started {entry.record.scenario_type} framework lifecycle (fixed dt={entry.record.config.time_step_s}s, seed={entry.record.config.random_seed}).",
                provenance="simulated",
            )
            return entry.record.model_copy(deep=True)

    def pause(self, scenario_id: str) -> DisasterScenarioRecord:
        with self._lock:
            entry = self._get_entry(scenario_id)
            ensure_transition(entry.record.status, "paused")
            entry.record.status = "paused"
            self._log(entry, "scenario_paused", f"Paused at t={entry.record.sim_time_s:.1f}s.")
            return entry.record.model_copy(deep=True)

    def resume(self, scenario_id: str) -> DisasterScenarioRecord:
        with self._lock:
            entry = self._get_entry(scenario_id)
            if entry.record.status != "paused":
                raise InvalidTransitionError(
                    f"Cannot resume scenario in status '{entry.record.status}'. Only 'paused' scenarios can resume."
                )
            running_count = sum(1 for s in self._scenarios.values() if s.record.status == "running")
            if running_count >= self._limits.max_concurrent_scenarios:
                raise ResourceLimitError(
                    f"Maximum concurrent running scenarios ({self._limits.max_concurrent_scenarios}) reached."
                )
            entry.record.status = "running"
            self._log(entry, "scenario_resumed", f"Resumed at t={entry.record.sim_time_s:.1f}s.")
            return entry.record.model_copy(deep=True)

    def step(self, scenario_id: str) -> DisasterScenarioRecord:
        with self._lock:
            entry = self._get_entry(scenario_id)
            if entry.record.status not in ("validated", "paused", "running"):
                raise InvalidTransitionError(
                    f"Cannot step scenario in status '{entry.record.status}'. Validate, pause, or start it first."
                )
            if entry.runtime.sim_time_s >= entry.record.config.max_duration_s:
                entry.record.status = "completed"
                self._log(entry, "scenario_completed", "Maximum simulation duration already reached.")
                return entry.record.model_copy(deep=True)

            engine = self._engines[entry.record.scenario_type]
            entry.runtime, msg = engine.step(entry.runtime, entry.record.config)
            self._sync_runtime_to_record(entry)
            if entry.runtime.sim_time_s >= entry.record.config.max_duration_s:
                entry.record.status = "completed"
                self._log(entry, "scenario_step", msg, provenance="simulated")
                self._log(entry, "scenario_completed", f"Reached max_duration_s ({entry.record.config.max_duration_s}s).")
            else:
                if entry.record.status == "validated":
                    entry.record.status = "paused"
                self._log(entry, "scenario_step", msg, provenance="simulated")
            return entry.record.model_copy(deep=True)

    def reset(self, scenario_id: str) -> DisasterScenarioRecord:
        with self._lock:
            entry = self._get_entry(scenario_id)
            ensure_transition(entry.record.status, "validated")
            engine = self._engines[entry.record.scenario_type]
            entry.runtime = engine.reset(entry.record.config)
            self._sync_runtime_to_record(entry)
            entry.record.status = "validated"
            entry.record.last_error = None
            self._log(
                entry,
                "scenario_reset",
                f"Reset scenario to t=0.0s (seed={entry.record.config.random_seed}, digest={entry.runtime.rng_state_digest}).",
                provenance="unavailable",
            )
            return entry.record.model_copy(deep=True)

    def stop(self, scenario_id: str) -> DisasterScenarioRecord:
        with self._lock:
            entry = self._get_entry(scenario_id)
            if entry.record.status == "stopped":
                return entry.record.model_copy(deep=True)
            ensure_transition(entry.record.status, "stopped")
            engine = self._engines[entry.record.scenario_type]
            engine.cleanup(entry.runtime)
            entry.record.active_objects = 0
            entry.record.status = "stopped"
            self._log(entry, "scenario_stopped", f"Stopped and released runtime state at t={entry.record.sim_time_s:.1f}s.")
            return entry.record.model_copy(deep=True)

    def get_state(self, scenario_id: str) -> DisasterScenarioStateResponse:
        with self._lock:
            entry = self._get_entry(scenario_id)
            rec = entry.record
            pct = (
                round(min(100.0, (rec.sim_time_s / rec.config.max_duration_s) * 100.0), 1)
                if rec.config.max_duration_s > 0
                else 0.0
            )
            return DisasterScenarioStateResponse(
                scenario_id=rec.scenario_id,
                scenario_type=rec.scenario_type,
                name=rec.name,
                location_name=rec.location_name,
                status=rec.status,
                framework_only=True,
                model_version=rec.model_version,
                sim_time_s=rec.sim_time_s,
                time_step_s=rec.config.time_step_s,
                max_duration_s=rec.config.max_duration_s,
                progress_pct=pct,
                step_count=rec.step_count,
                random_seed=rec.config.random_seed,
                rng_state_digest=rec.rng_state_digest,
                active_objects=rec.active_objects,
                provenance="unavailable",
                input_refs=list(rec.input_refs),
                warnings=list(entry.metadata_warnings),
                hazard_outputs={},
                updated_at=rec.updated_at,
            )

    def get_events(self, scenario_id: str, *, limit: int = 100) -> list[DisasterEvent]:
        with self._lock:
            entry = self._get_entry(scenario_id)
            safe_limit = max(1, min(self._limits.max_event_history, limit))
            return list(entry.events)[-safe_limit:]


_GLOBAL_MANAGER: DisasterScenarioManager | None = None
_MANAGER_LOCK = threading.Lock()


def get_disaster_manager(settings: Settings) -> DisasterScenarioManager:
    global _GLOBAL_MANAGER
    with _MANAGER_LOCK:
        if _GLOBAL_MANAGER is None:
            _GLOBAL_MANAGER = DisasterScenarioManager(settings)
        return _GLOBAL_MANAGER
