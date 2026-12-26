"""Step 6.5.4: thread-safe lifecycle, staleness checks and analytics for evacuation simulation.

Owns only its own sessions. It reads one immutable snapshot of a validated allocation from
EvacuationFoundationService and never mutates allocation, hazard or traffic state.
Lock order: simulation -> evacuation -> hazard sources.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from app.disaster.evacuation.simulation_engine import EvacuationSimulation, travel_stats
from app.disaster.evacuation.simulation_schemas import (
    MAX_SIM_SESSIONS,
    MAX_SIM_VEHICLES,
    VEHICLE_SPACE_M,
    SimulationConfig,
    SimulationStepRequest,
)
from app.disaster.lifecycle import InvalidTransitionError
from app.disaster.manager import ResourceLimitError
from app.traffic.road_graph import RoadGraph

_LIMITATIONS = [
    "Screening simulation, NOT a validated emergency-response prediction. No live traffic.",
    "Only evacuation vehicles are simulated: no background traffic, signals, turning delays or incidents.",
    "Road capacity and queue storage are ESTIMATED from road class and lane count.",
    "Every vehicle occupies one 7.5 m space; vehicle_mix is not modelled.",
    "Pedestrian movement is UNAVAILABLE (the road graph is vehicular only).",
    "Snapshot routes are fixed; vehicles are never rerouted.",
]


@dataclass
class _Session:
    sim: EvacuationSimulation
    token: object  # the allocation result this snapshot came from
    summary: object
    outcomes: list
    warnings: list
    status: str = "configured"
    stale_reason: str | None = None


class EvacuationSimulationService:
    def __init__(self, evac) -> None:
        self._evac = evac
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.RLock()

    # ---- helpers ----
    def _session(self, scenario_id: str, graph: RoadGraph | None) -> _Session:
        """Look up a session and re-check that its allocation is still the current one."""
        self._evac.ensure_scenario(scenario_id)
        sess = self._sessions.get(scenario_id)
        if sess is None:
            raise InvalidTransitionError("Simulation is not configured. Run configure first.")
        self._refresh(scenario_id, sess, graph)
        return sess

    def _refresh(self, scenario_id: str, sess: _Session, graph: RoadGraph | None) -> None:
        if sess.status == "stale":
            return
        reason = self._evac.simulation_stale_reason(scenario_id, graph, sess.token)
        if reason:
            sess.status, sess.stale_reason = "stale", reason
            sess.sim.log_lifecycle("stale")

    @staticmethod
    def _require(sess: _Session, *allowed: str) -> None:
        if sess.status == "stale":
            raise InvalidTransitionError(
                f"Simulation is stale: {sess.stale_reason} Run assessment and allocation again, then configure."
            )
        if sess.status not in allowed:
            raise InvalidTransitionError(
                f"Not allowed while the simulation is '{sess.status}' (needs {' or '.join(allowed)})."
            )

    def _build(self, scenario_id: str, graph: RoadGraph | None, config: SimulationConfig) -> _Session:
        inputs, token, summary, outcomes, warnings = self._evac.simulation_inputs(
            scenario_id, graph, max_vehicles=min(config.max_vehicles, MAX_SIM_VEHICLES)
        )
        return _Session(EvacuationSimulation(inputs, config), token, summary, outcomes, warnings)

    # ---- lifecycle ----
    def validate(self, scenario_id: str, graph, config: SimulationConfig | None = None) -> dict:
        with self._lock:
            try:
                sess = self._build(scenario_id, graph, config or SimulationConfig())
            except (ValueError, ResourceLimitError) as exc:
                return {"scenario_id": scenario_id, "valid": False, "errors": [str(exc)]}
            return {
                "scenario_id": scenario_id, "valid": True, "errors": [],
                "vehicles": len(sess.sim.vehicles), "routes": len(sess.sim.inputs.routes),
                "warnings": sess.warnings,
            }

    def configure(self, scenario_id: str, graph, config: SimulationConfig | None = None) -> dict:
        with self._lock:
            existing = self._sessions.get(scenario_id)
            if existing is not None and existing.status == "running":
                raise InvalidTransitionError("Pause or stop the running simulation before configuring.")
            if existing is None and len(self._sessions) >= MAX_SIM_SESSIONS:
                raise ResourceLimitError(f"At most {MAX_SIM_SESSIONS} evacuation simulations may exist at once.")
            sess = self._build(scenario_id, graph, config or SimulationConfig())
            self._sessions[scenario_id] = sess
            return self._state(scenario_id, sess)

    def _transition(self, scenario_id: str, graph, target: str, event: str, *allowed: str) -> dict:
        with self._lock:
            sess = self._session(scenario_id, graph)
            self._require(sess, *allowed)
            sess.status = target
            sess.sim.log_lifecycle(event)
            return self._state(scenario_id, sess)

    def start(self, scenario_id: str, graph) -> dict:
        return self._transition(scenario_id, graph, "running", "started", "configured")

    def pause(self, scenario_id: str, graph) -> dict:
        return self._transition(scenario_id, graph, "paused", "paused", "running")

    def resume(self, scenario_id: str, graph) -> dict:
        return self._transition(scenario_id, graph, "running", "resumed", "paused")

    def stop(self, scenario_id: str, graph) -> dict:
        with self._lock:
            sess = self._session(scenario_id, graph)
            if sess.status != "stale":
                self._require(sess, "configured", "running", "paused", "completed")
                sess.status = "stopped"
                sess.sim.log_lifecycle("stopped")
            return self._state(scenario_id, sess)

    def stop_if_present(self, scenario_id: str) -> None:
        with self._lock:
            sess = self._sessions.get(scenario_id)
            if sess is not None and sess.status != "stale":
                sess.status = "stopped"
                sess.sim.log_lifecycle("stopped")

    def step(self, scenario_id: str, graph, request: SimulationStepRequest | None = None) -> dict:
        req = request or SimulationStepRequest()
        with self._lock:
            sess = self._session(scenario_id, graph)
            self._require(sess, "running", "paused")
            if sess.status == "paused" and req.steps != 1:
                raise InvalidTransitionError("A paused simulation advances one step at a time; resume to run more.")
            deadline = time.monotonic() + req.max_computation_ms / 1000.0
            executed = 0
            while executed < req.steps and not sess.sim.done:
                sess.sim.step()
                executed += 1
                if time.monotonic() >= deadline:
                    break
            if sess.sim.done:
                sess.status = "completed"
            self._refresh(scenario_id, sess, graph)  # inputs may have changed while stepping
            out = self._state(scenario_id, sess)
            out["steps_executed"] = executed
            return out

    def reset(self, scenario_id: str, graph) -> dict:
        with self._lock:
            sess = self._session(scenario_id, graph)
            self._require(sess, "configured", "running", "paused", "completed", "stopped")
            fresh = _Session(
                EvacuationSimulation(sess.sim.inputs, sess.sim.config),
                sess.token, sess.summary, sess.outcomes, sess.warnings,
            )
            self._sessions[scenario_id] = fresh
            return self._state(scenario_id, fresh)

    def cleanup_scenario(self, scenario_id: str) -> None:
        with self._lock:
            self._sessions.pop(scenario_id, None)

    # ---- reads ----
    def state(self, scenario_id: str, graph, *, max_vehicles: int = 0) -> dict:
        with self._lock:
            return self._state(scenario_id, self._session(scenario_id, graph), max_vehicles)

    def _state(self, scenario_id: str, sess: _Session, max_vehicles: int = 0) -> dict:
        sim = sess.sim
        dispatched = sum(1 for v in sim.vehicles if v.depart_s is not None)
        out = {
            "scenario_id": scenario_id,
            "status": sess.status,
            "stale_reason": sess.stale_reason,
            "end_reason": sim.end_reason,
            "framework_only": True,
            "step_count": sim.step_count,
            "sim_time_s": round(sim.time_s, 4),
            "timestep_s": sim.config.timestep_s,
            "seed": sim.config.seed,
            "vehicles_total": len(sim.vehicles),
            "vehicles_waiting": len(sim.vehicles) - dispatched,
            "vehicles_in_transit": dispatched - sim.arrived,
            "vehicles_arrived": sim.arrived,
            "vehicles": [],
        }
        for i, v in enumerate(sim.vehicles):
            if len(out["vehicles"]) >= max_vehicles:
                break
            pos = sim.position(i)
            if pos:
                out["vehicles"].append({"vehicle_id": v.vehicle_id, "persons": v.persons, **pos})
        return out

    def events(self, scenario_id: str, graph, *, after_seq: int = 0, limit: int = 500) -> dict:
        with self._lock:
            sim = self._session(scenario_id, graph).sim
            rows = [e for e in sim.events if e["seq"] > after_seq][:limit]
            return {
                "scenario_id": scenario_id,
                "total_events": sim.event_count,
                "dropped_events": sim.event_count - len(sim.events),
                "events": rows,
            }

    def analytics(self, scenario_id: str, graph) -> dict:
        with self._lock:
            sess = self._session(scenario_id, graph)
            sim, summary = sess.sim, sess.summary
            routes = sim.inputs.routes

            def blank() -> dict:
                return {"allocated_vehicles": 0, "dispatched_vehicles": 0, "arrived_vehicles": 0,
                        "allocated_persons": 0, "persons_evacuated": 0}

            zones: dict[str, dict] = {}
            cohorts: dict[tuple, dict] = {}
            total = blank()
            inbound = {sid: 0 for sid in sim.inputs.shelters}
            for v in sim.vehicles:
                r = routes[v.route]
                for row in (total, zones.setdefault(r.zone_id, blank()),
                            cohorts.setdefault((r.zone_id, r.cohort_id), blank())):
                    row["allocated_vehicles"] += 1
                    row["allocated_persons"] += v.persons
                    row["dispatched_vehicles"] += v.depart_s is not None
                    if v.arrive_s is not None:
                        row["arrived_vehicles"] += 1
                        row["persons_evacuated"] += v.persons
                if v.depart_s is not None and v.arrive_s is None:
                    inbound[r.shelter_id] += v.persons

            # Cohorts with nothing routed must still appear, with their demand left over.
            for o in sess.outcomes:
                zones.setdefault(o.zone_id, blank())
                cohorts.setdefault((o.zone_id, o.cohort_id), blank())
            for row in (*zones.values(), *cohorts.values()):
                row["total_persons"] = row["total_vehicles"] = 0
            for key, persons in sim.inputs.cohort_persons.items():
                for row in (zones[key[0]], cohorts[key]):
                    row["total_persons"] += persons
                    row["total_vehicles"] += sim.inputs.cohort_vehicles[key]
            for row in (*zones.values(), *cohorts.values()):
                row["unallocated_persons"] = row["total_persons"] - row["allocated_persons"]
                row["unallocated_vehicles"] = row["total_vehicles"] - row["allocated_vehicles"]
                row["persons_remaining"] = row["total_persons"] - row["persons_evacuated"]

            queues = sim.queue_lengths()
            bottlenecks = sorted(
                (
                    {"edge_id": eid, "queued_now": queues.get(eid, 0), "max_queue": e.max_queue,
                     "total_delay_s": round(e.delay_s, 2), "vehicles_passed": e.exits,
                     "storage_vehicles": e.storage}
                    for eid, e in sim.edges.items() if e.max_queue or e.delay_s > 1e-9
                ),
                key=lambda b: (-b["total_delay_s"], -b["max_queue"], b["edge_id"]),
            )
            done = [v for v in sim.vehicles if v.arrive_s is not None]
            return {
                "scenario_id": scenario_id,
                "status": sess.status,
                "sim_time_s": round(sim.time_s, 4),
                "demand": {
                    "total_persons": summary.total_known_persons,
                    "total_vehicles": summary.total_known_vehicles,
                    "allocated_persons": summary.allocated_persons,
                    "allocated_vehicles": summary.allocated_vehicles,
                    "unallocated_persons": summary.unallocated_persons,
                    "unallocated_vehicles": summary.unallocated_vehicles,
                    "unavailable_demand_items": summary.unavailable_demand_items,
                    "unallocated_by_reason": dict(summary.failures_by_reason),
                },
                "progress": {
                    "dispatched_vehicles": total["dispatched_vehicles"],
                    "vehicles_in_transit": total["dispatched_vehicles"] - total["arrived_vehicles"],
                    "arrived_vehicles": total["arrived_vehicles"],
                    "persons_evacuated": total["persons_evacuated"],
                    "persons_remaining": summary.total_known_persons - total["persons_evacuated"],
                },
                "shelters": [
                    {"shelter_id": sid, "name": name, "capacity_persons": cap,
                     "occupancy_persons": sim.occupancy[sid], "inbound_persons": inbound[sid],
                     "remaining_capacity_persons": cap - sim.occupancy[sid]}
                    for sid, (name, cap) in sorted(sim.inputs.shelters.items())
                ],
                "zones": [{"zone_id": z, **row} for z, row in sorted(zones.items())],
                "cohorts": [
                    {"zone_id": z, "cohort_id": c, **row}
                    for (z, c), row in sorted(cohorts.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))
                ],
                "travel_time_from_release": travel_stats([v.arrive_s - v.release_s for v in done]),
                "travel_time_on_road": travel_stats([v.arrive_s - v.depart_s for v in done]),
                "queued_vehicles": sum(queues.values()),
                "bottlenecks": bottlenecks[:10],
            }

    def diagnostics(self, scenario_id: str, graph) -> dict:
        with self._lock:
            sess = self._session(scenario_id, graph)
            sim = sess.sim
            used = [sim.inputs.edges[eid] for eid in sim.edges]
            return {
                "scenario_id": scenario_id,
                "status": sess.status,
                "stale_reason": sess.stale_reason,
                "end_reason": sim.end_reason,
                "model": "point-queue with storage limits (spillback)",
                "edges_used": len(used),
                "verified_speed_edges": sum(e.speed_status == "verified" for e in used),
                "verified_lane_edges": sum(e.lanes_status == "verified" for e in used),
                "vehicle_space_m": VEHICLE_SPACE_M,
                "data_provenance": {
                    "road_geometry": "OBSERVED (OSM-derived map data)",
                    "speed_limits": "OBSERVED where tagged, otherwise ESTIMATED class defaults",
                    "road_capacity": "ESTIMATED",
                    "queue_storage": "ESTIMATED",
                    "route_lengths": "DERIVED",
                    "demand_and_shelters": "USER_DEFINED",
                    "vehicle_movement": "SIMULATED",
                    "live_traffic": "UNAVAILABLE",
                    "pedestrian_movement": "UNAVAILABLE",
                },
                "warnings": sess.warnings,
                "limitations": list(_LIMITATIONS),
            }


_SERVICE: EvacuationSimulationService | None = None
_SERVICE_LOCK = threading.Lock()


def get_evacuation_simulation_service(evac) -> EvacuationSimulationService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None or _SERVICE._evac is not evac:
            _SERVICE = EvacuationSimulationService(evac)
        return _SERVICE
