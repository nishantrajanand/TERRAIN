# Step 6.5.4: Evacuation simulation and analytics

## Modules and data ownership
| Module (backend/app/disaster/evacuation) | Owns |
|---|---|
| `simulation_schemas.py` | Strict request models and resource limits |
| `simulation_engine.py` | Vehicles, queues, shelter occupancy, events. Pure: no services, no TrafficManager |
| `simulation_service.py` | One session per scenario, lifecycle, staleness, analytics |
| `road_hazard.py` (additions) | Copies the validated allocation into immutable `SimulationInputs` |

The active road graph is read, never written. Lock order: simulation, then evacuation, then hazard sources.

## Lifecycle
`configured -> running <-> paused -> completed | stopped`, plus `stale`.
There is no background clock: time advances only through `step`. A running simulation accepts
1-3600 steps per request (also bounded by `max_computation_ms`); a paused one accepts one.

Any change to the allocation's inputs makes the session `stale`: it freezes, and only `stop`
or a new `configure` (after a new assessment and allocation) applies. Nothing is rerouted.

## Endpoints
Under `/api/v1/disaster/scenarios/{id}/evacuation/simulation`:
POST `validate`, `configure`, `start`, `pause`, `resume`, `step`, `reset`, `stop`;
GET `state` (`max_vehicles` adds positions), `events`, `analytics`, `diagnostics`.
Errors: 404 unknown scenario, 409 wrong state or stale, 400 unusable inputs or limits, 422 invalid request.

## Traffic model
Each directed edge is a FIFO queue: free-flow time (length / speed x hazard delay multiplier),
exit headway 3600 / capacity_vph, and room for floor(lanes x length / 7.5 m) vehicles (at least 1).
A full downstream edge holds vehicles upstream. Travel times do not depend on the timestep.
`max_queue` is sampled at step ends, so it can. A circular wait ends the run as `gridlock`.

The seed orders vehicles that are released at the same time and mixes a cohort's vehicles across
its routes. Release times follow the cohort's departure schedule. A route's persons are split as
evenly as possible between its vehicles (derived).

## Data provenance
Road geometry: map data. Speed and lanes: tagged or estimated. Capacity and storage: estimated.
Demand and shelters: user-defined. Movement: simulated. Live traffic and pedestrians: unavailable.

## Limitations
- Screening model; not calibrated or validated against observed evacuations.
- No background traffic, signals, turning delays, overtaking or rerouting.
- Partial first and last road segments still use the whole edge's storage and capacity.
- Every vehicle takes one 7.5 m space; `vehicle_mix` is ignored. Shelters start empty.
- Sessions are in memory (at most 8) and are lost when the server restarts.
- Each step request re-fingerprints the road graph, so prefer batches on large graphs.

## Activation
`EVACUATION` stays `framework_only=True`; the generic scenario start/step remains a placeholder.

## Checks
`tests/backend/test_step654_simulation.py`, `tests/live/step654_live_check.py`,
`tests/live/step654_benchmark.py`.
