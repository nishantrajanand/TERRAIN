"""FastAPI endpoints for Step 6.1: Disaster Simulation Foundation & Scenario Engine."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.disaster.ai_tools import answer_disaster_query
from app.disaster.earthquake.schemas import (
    EarthquakeBuildingsResponse,
    EarthquakeDiagnosticsResponse,
    EarthquakeInfrastructureResponse,
    EarthquakePrepareRequest,
    EarthquakeProvenanceResponse,
    EarthquakeScenarioConfig,
    EarthquakeShakingResponse,
    EarthquakeStateResponse,
)
from app.disaster.earthquake.service import EarthquakeScreeningService, get_earthquake_service
from app.disaster.evacuation.allocation_schemas import (
    AllocationDiagnosticsResponse,
    AllocationResultResponse,
    AllocationRoutesResponse,
    AllocationRunRequest,
    AllocationValidationResponse,
)
from app.disaster.evacuation.demand import (
    EvacuationDemandRequest,
    EvacuationDemandResponse,
)
from app.disaster.evacuation.road_hazard import (
    EvacuationFoundationService,
    get_evacuation_service,
)
from app.disaster.evacuation.shelters import (
    EvacuationFacilityCandidatesResponse,
    EvacuationSheltersRequest,
    EvacuationSheltersResponse,
    MAX_FACILITY_CANDIDATES,
    SnapRequest,
    SnapResult,
)
from app.disaster.evacuation.schemas import (
    EvacuationAssessRoadsRequest,
    EvacuationClosuresRequest,
    EvacuationConfigureRequest,
    EvacuationDiagnosticsResponse,
    EvacuationRoadAssessmentResponse,
    RoadStatus,
)
from app.disaster.evacuation.simulation_schemas import SimulationConfig, SimulationStepRequest
from app.disaster.evacuation.simulation_service import (
    EvacuationSimulationService,
    get_evacuation_simulation_service,
)
from app.disaster.fire.schemas import (
    FireDiagnosticsResponse,
    FireExposureRequest,
    FireExposureSummary,
    FireHeatResponse,
    FirePrepareRequest,
    FireScenarioConfig,
    FireSpreadResponse,
    FireStateResponse,
)
from app.disaster.fire.service import FireScreeningService, get_fire_service
from app.disaster.flood.schemas import (
    FloodDiagnosticsResponse,
    FloodExposureRequest,
    FloodExposureSummary,
    FloodExtentResponse,
    FloodFlowResponse,
    FloodScenarioConfig,
    FloodStateResponse,
)
from app.disaster.flood.service import FloodScreeningService, get_flood_service
from app.disaster.lifecycle import InvalidTransitionError
from app.disaster.manager import (
    DisasterScenarioManager,
    ResourceLimitError,
    ScenarioNotFoundError,
    get_disaster_manager,
)
from app.schemas.disaster import (
    DisasterAIQueryRequest,
    DisasterAIQueryResponse,
    DisasterEvent,
    DisasterScenarioCreateRequest,
    DisasterScenarioRecord,
    DisasterScenarioStateResponse,
    DisasterScenarioTypeMeta,
    DisasterScenarioUpdateRequest,
    DisasterStatusResponse,
    DisasterValidationResult,
)
from app.traffic.manager import get_traffic_manager

router = APIRouter(prefix="/disaster", tags=["Disaster"])


def _manager(settings: Settings = Depends(get_settings)) -> DisasterScenarioManager:
    return get_disaster_manager(settings)


def _flood(
    settings: Settings = Depends(get_settings),
    manager: DisasterScenarioManager = Depends(_manager),
) -> FloodScreeningService:
    return get_flood_service(settings, manager)


def _fire(
    settings: Settings = Depends(get_settings),
    manager: DisasterScenarioManager = Depends(_manager),
) -> FireScreeningService:
    return get_fire_service(settings, manager)


def _eq(
    settings: Settings = Depends(get_settings),
    manager: DisasterScenarioManager = Depends(_manager),
) -> EarthquakeScreeningService:
    return get_earthquake_service(settings, manager)


def _evac(
    settings: Settings = Depends(get_settings),
    manager: DisasterScenarioManager = Depends(_manager),
    flood: FloodScreeningService = Depends(_flood),
    fire: FireScreeningService = Depends(_fire),
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EvacuationFoundationService:
    return get_evacuation_service(settings, manager, flood, fire, eq)


def _evac_sim(evac: EvacuationFoundationService = Depends(_evac)) -> EvacuationSimulationService:
    return get_evacuation_simulation_service(evac)


def _active_road_graph():
    tm = get_traffic_manager()
    with tm._lock:  # read-only snapshot reference; never mutates TrafficManager
        return tm._graph


def _handle_err(exc: Exception) -> None:
    if isinstance(exc, ScenarioNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, InvalidTransitionError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, ResourceLimitError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    raise exc


@router.get("/status", response_model=DisasterStatusResponse, summary="Disaster module & resource limits status")
async def read_disaster_status(
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterStatusResponse:
    return manager.get_status()


@router.get("/scenario-types", response_model=list[DisasterScenarioTypeMeta], summary="List supported disaster scenario types")
async def read_scenario_types(
    manager: DisasterScenarioManager = Depends(_manager),
) -> list[DisasterScenarioTypeMeta]:
    return manager.get_scenario_types()


@router.post("/scenarios", response_model=DisasterScenarioRecord, status_code=status.HTTP_201_CREATED, summary="Create a disaster scenario")
async def create_scenario(
    payload: DisasterScenarioCreateRequest,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterScenarioRecord:
    traffic_built = False
    try:
        traffic_built = bool(get_traffic_manager().get_status().network_built)
    except Exception:
        traffic_built = False
    try:
        return manager.create_scenario(payload, traffic_network_built=traffic_built)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.get("/scenarios", response_model=list[DisasterScenarioRecord], summary="List disaster scenarios")
async def list_scenarios(
    location_name: str | None = Query(default=None, max_length=120),
    manager: DisasterScenarioManager = Depends(_manager),
) -> list[DisasterScenarioRecord]:
    return manager.list_scenarios(location_name=location_name)


@router.get("/scenarios/{scenario_id}", response_model=DisasterScenarioRecord, summary="Get scenario details")
async def read_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterScenarioRecord:
    try:
        return manager.get_scenario(scenario_id)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.put("/scenarios/{scenario_id}", response_model=DisasterScenarioRecord, summary="Update scenario configuration")
async def update_scenario(
    scenario_id: str,
    payload: DisasterScenarioUpdateRequest,
    manager: DisasterScenarioManager = Depends(_manager),
    evac: EvacuationFoundationService = Depends(_evac),
) -> DisasterScenarioRecord:
    try:
        record = manager.update_scenario(scenario_id, payload)
        evac.invalidate_scenario_allocation(scenario_id, "Evacuation scenario configuration changed.")
        return record
    except Exception as exc:
        _handle_err(exc)
        raise


@router.delete("/scenarios/{scenario_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete scenario and release resources")
async def delete_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
    flood: FloodScreeningService = Depends(_flood),
    fire: FireScreeningService = Depends(_fire),
    eq: EarthquakeScreeningService = Depends(_eq),
    evac: EvacuationFoundationService = Depends(_evac),
    sim: EvacuationSimulationService = Depends(_evac_sim),
) -> None:
    try:
        flood.cleanup_scenario(scenario_id)
        fire.cleanup_scenario(scenario_id)
        eq.cleanup_scenario(scenario_id)
        manager.delete_scenario(scenario_id)
        evac.cleanup_scenario(scenario_id)
        await run_in_threadpool(sim.cleanup_scenario, scenario_id)  # may wait for a running step
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/scenarios/{scenario_id}/validate", response_model=DisasterValidationResult, summary="Validate scenario config and limits")
async def validate_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterValidationResult:
    try:
        return manager.validate_scenario(scenario_id)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/scenarios/{scenario_id}/start", response_model=DisasterScenarioRecord, summary="Start scenario lifecycle")
async def start_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterScenarioRecord:
    try:
        return manager.start(scenario_id)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/scenarios/{scenario_id}/pause", response_model=DisasterScenarioRecord, summary="Pause scenario")
async def pause_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterScenarioRecord:
    try:
        return manager.pause(scenario_id)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/scenarios/{scenario_id}/resume", response_model=DisasterScenarioRecord, summary="Resume paused scenario")
async def resume_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterScenarioRecord:
    try:
        return manager.resume(scenario_id)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/scenarios/{scenario_id}/step", response_model=DisasterScenarioRecord, summary="Execute one deterministic time step")
async def step_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterScenarioRecord:
    try:
        return manager.step(scenario_id)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/scenarios/{scenario_id}/reset", response_model=DisasterScenarioRecord, summary="Reset scenario to t=0")
async def reset_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
    evac: EvacuationFoundationService = Depends(_evac),
) -> DisasterScenarioRecord:
    try:
        record = manager.reset(scenario_id)
        evac.invalidate_scenario_allocation(scenario_id, "Evacuation scenario was reset.")
        return record
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/scenarios/{scenario_id}/stop", response_model=DisasterScenarioRecord, summary="Stop scenario and clean up")
async def stop_scenario(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
    sim: EvacuationSimulationService = Depends(_evac_sim),
) -> DisasterScenarioRecord:
    try:
        record = manager.stop(scenario_id)
        await run_in_threadpool(sim.stop_if_present, scenario_id)
        return record
    except Exception as exc:
        _handle_err(exc)
        raise


@router.get("/scenarios/{scenario_id}/state", response_model=DisasterScenarioStateResponse, summary="Retrieve scenario runtime state")
async def read_scenario_state(
    scenario_id: str,
    manager: DisasterScenarioManager = Depends(_manager),
) -> DisasterScenarioStateResponse:
    try:
        return manager.get_state(scenario_id)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.get("/scenarios/{scenario_id}/events", response_model=list[DisasterEvent], summary="Retrieve bounded scenario event log")
async def read_scenario_events(
    scenario_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    manager: DisasterScenarioManager = Depends(_manager),
) -> list[DisasterEvent]:
    try:
        return manager.get_events(scenario_id, limit=limit)
    except Exception as exc:
        _handle_err(exc)
        raise


@router.post("/ai/query", response_model=DisasterAIQueryResponse, summary="Grounded local AI query for disaster scenarios")
async def query_disaster_ai(
    payload: DisasterAIQueryRequest,
    manager: DisasterScenarioManager = Depends(_manager),
    fire: FireScreeningService = Depends(_fire),
    eq: EarthquakeScreeningService = Depends(_eq),
    settings: Settings = Depends(get_settings),
) -> DisasterAIQueryResponse:
    return await answer_disaster_query(
        manager,
        settings,
        prompt=payload.prompt,
        scenario_id=payload.scenario_id,
        use_ollama=payload.use_ollama,
        fire_service=fire,
        earthquake_service=eq,
    )


# --- Step 6.2: Flood & Water Inundation Screening Endpoints ---


@router.post("/scenarios/{scenario_id}/flood/configure", response_model=FloodDiagnosticsResponse)
async def configure_flood(
    scenario_id: str,
    payload: FloodScenarioConfig,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodDiagnosticsResponse:
    try:
        return flood.configure(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/flood/validate", response_model=FloodDiagnosticsResponse)
async def validate_flood(
    scenario_id: str,
    flood: FloodScreeningService = Depends(_flood),
    manager: DisasterScenarioManager = Depends(_manager),
) -> FloodDiagnosticsResponse:
    try:
        manager.validate_scenario(scenario_id)
        return flood.get_diagnostics(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/flood/prepare-terrain", response_model=FloodDiagnosticsResponse)
async def prepare_flood_terrain(
    scenario_id: str,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodDiagnosticsResponse:
    try:
        return await flood.prepare_terrain(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/flood/run", response_model=FloodStateResponse)
async def run_flood(
    scenario_id: str,
    max_steps: int = Query(default=30, ge=1, le=120),
    flood: FloodScreeningService = Depends(_flood),
) -> FloodStateResponse:
    try:
        return await flood.run_screening(scenario_id, max_steps=max_steps)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/flood/step", response_model=FloodStateResponse)
async def step_flood(
    scenario_id: str,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodStateResponse:
    try:
        return await flood.step_once(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/flood/reset", response_model=FloodStateResponse)
async def reset_flood(
    scenario_id: str,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodStateResponse:
    try:
        return flood.reset_flood(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/flood/state", response_model=FloodStateResponse)
async def read_flood_state(
    scenario_id: str,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodStateResponse:
    try:
        return flood.get_state(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/flood/extent", response_model=FloodExtentResponse)
async def read_flood_extent(
    scenario_id: str,
    max_cells: int = Query(default=1200, ge=1, le=2500),
    flood: FloodScreeningService = Depends(_flood),
) -> FloodExtentResponse:
    try:
        return flood.get_extent(scenario_id, max_cells=max_cells)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/flood/depth", response_model=FloodExtentResponse)
async def read_flood_depth(
    scenario_id: str,
    max_cells: int = Query(default=1200, ge=1, le=2500),
    flood: FloodScreeningService = Depends(_flood),
) -> FloodExtentResponse:
    try:
        return flood.get_extent(scenario_id, max_cells=max_cells)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/flood/flow", response_model=FloodFlowResponse)
async def read_flood_flow(
    scenario_id: str,
    max_vectors: int = Query(default=240, ge=10, le=500),
    flood: FloodScreeningService = Depends(_flood),
) -> FloodFlowResponse:
    try:
        return flood.get_flow(scenario_id, max_vectors=max_vectors)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/flood/exposure", response_model=FloodExposureSummary)
async def compute_flood_exposure(
    scenario_id: str,
    payload: FloodExposureRequest,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodExposureSummary:
    try:
        return flood.evaluate_exposure(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/flood/exposure", response_model=FloodExposureSummary)
async def read_flood_exposure(
    scenario_id: str,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodExposureSummary:
    try:
        return flood.get_last_exposure(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/flood/diagnostics", response_model=FloodDiagnosticsResponse)
async def read_flood_diagnostics(
    scenario_id: str,
    flood: FloodScreeningService = Depends(_flood),
) -> FloodDiagnosticsResponse:
    try:
        return flood.get_diagnostics(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# --- Step 6.3: Fire & Heat Propagation Screening Endpoints ---


@router.post("/scenarios/{scenario_id}/fire/configure", response_model=FireDiagnosticsResponse)
async def configure_fire(
    scenario_id: str,
    payload: FireScenarioConfig,
    fire: FireScreeningService = Depends(_fire),
) -> FireDiagnosticsResponse:
    try:
        return fire.configure(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/fire/validate", response_model=FireDiagnosticsResponse)
async def validate_fire(
    scenario_id: str,
    fire: FireScreeningService = Depends(_fire),
) -> FireDiagnosticsResponse:
    try:
        return fire.validate(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/fire/prepare", response_model=FireDiagnosticsResponse)
async def prepare_fire(
    scenario_id: str,
    payload: FirePrepareRequest | None = None,
    fire: FireScreeningService = Depends(_fire),
) -> FireDiagnosticsResponse:
    try:
        return await fire.prepare(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/fire/run", response_model=FireStateResponse)
async def run_fire(
    scenario_id: str,
    max_steps: int = Query(default=20, ge=1, le=120),
    fire: FireScreeningService = Depends(_fire),
) -> FireStateResponse:
    try:
        return await fire.run_screening(scenario_id, max_steps=max_steps)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/fire/step", response_model=FireStateResponse)
async def step_fire(
    scenario_id: str,
    fire: FireScreeningService = Depends(_fire),
) -> FireStateResponse:
    try:
        return await fire.step_once(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/fire/reset", response_model=FireStateResponse)
async def reset_fire(
    scenario_id: str,
    fire: FireScreeningService = Depends(_fire),
) -> FireStateResponse:
    try:
        return fire.reset_fire(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/fire/state", response_model=FireStateResponse)
async def read_fire_state(
    scenario_id: str,
    fire: FireScreeningService = Depends(_fire),
) -> FireStateResponse:
    try:
        return fire.get_state(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/fire/spread", response_model=FireSpreadResponse)
async def read_fire_spread(
    scenario_id: str,
    max_cells: int = Query(default=1200, ge=1, le=2500),
    fire: FireScreeningService = Depends(_fire),
) -> FireSpreadResponse:
    try:
        return fire.get_spread(scenario_id, max_cells=max_cells)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/fire/heat", response_model=FireHeatResponse)
async def read_fire_heat(
    scenario_id: str,
    max_cells: int = Query(default=1200, ge=1, le=2500),
    fire: FireScreeningService = Depends(_fire),
) -> FireHeatResponse:
    try:
        return fire.get_heat(scenario_id, max_cells=max_cells)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/fire/exposure", response_model=FireExposureSummary)
async def compute_fire_exposure(
    scenario_id: str,
    payload: FireExposureRequest,
    fire: FireScreeningService = Depends(_fire),
) -> FireExposureSummary:
    try:
        return fire.evaluate_exposure(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/fire/exposure", response_model=FireExposureSummary)
async def read_fire_exposure(
    scenario_id: str,
    fire: FireScreeningService = Depends(_fire),
) -> FireExposureSummary:
    try:
        return fire.get_last_exposure(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/fire/diagnostics", response_model=FireDiagnosticsResponse)
async def read_fire_diagnostics(
    scenario_id: str,
    fire: FireScreeningService = Depends(_fire),
) -> FireDiagnosticsResponse:
    try:
        return fire.get_diagnostics(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# --- Step 6.4: Earthquake Impact & Vulnerability Screening Endpoints ---


@router.post("/scenarios/{scenario_id}/earthquake/configure", response_model=EarthquakeDiagnosticsResponse)
async def configure_earthquake(
    scenario_id: str,
    payload: EarthquakeScenarioConfig,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeDiagnosticsResponse:
    try:
        return eq.configure(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/earthquake/validate", response_model=EarthquakeDiagnosticsResponse)
async def validate_earthquake(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeDiagnosticsResponse:
    try:
        return eq.validate(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/earthquake/prepare", response_model=EarthquakeDiagnosticsResponse)
async def prepare_earthquake(
    scenario_id: str,
    payload: EarthquakePrepareRequest | None = None,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeDiagnosticsResponse:
    try:
        return await eq.prepare(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/earthquake/run", response_model=EarthquakeStateResponse)
async def run_earthquake(
    scenario_id: str,
    max_steps: int = Query(default=20, ge=1, le=120),
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeStateResponse:
    try:
        return await eq.run_screening(scenario_id, max_steps=max_steps)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/earthquake/step", response_model=EarthquakeStateResponse)
async def step_earthquake(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeStateResponse:
    try:
        return await eq.step_once(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/earthquake/reset", response_model=EarthquakeStateResponse)
async def reset_earthquake(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeStateResponse:
    try:
        return eq.reset_eq(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/earthquake/state", response_model=EarthquakeStateResponse)
async def read_earthquake_state(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeStateResponse:
    try:
        return eq.get_state(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/earthquake/shaking", response_model=EarthquakeShakingResponse)
async def read_earthquake_shaking(
    scenario_id: str,
    max_cells: int = Query(default=1200, ge=1, le=2500),
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeShakingResponse:
    try:
        return eq.get_shaking(scenario_id, max_cells=max_cells)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/earthquake/buildings", response_model=EarthquakeBuildingsResponse)
async def read_earthquake_buildings(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeBuildingsResponse:
    try:
        return eq.get_buildings(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/earthquake/infrastructure", response_model=EarthquakeInfrastructureResponse)
async def read_earthquake_infrastructure(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeInfrastructureResponse:
    try:
        return eq.get_infrastructure(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/earthquake/diagnostics", response_model=EarthquakeDiagnosticsResponse)
async def read_earthquake_diagnostics(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeDiagnosticsResponse:
    try:
        return eq.get_diagnostics(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/earthquake/provenance", response_model=EarthquakeProvenanceResponse)
async def read_earthquake_provenance(
    scenario_id: str,
    eq: EarthquakeScreeningService = Depends(_eq),
) -> EarthquakeProvenanceResponse:
    try:
        return eq.get_provenance(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Step 6.5.1: Evacuation Foundation (contracts, incident linking, road hazard screening)
# ---------------------------------------------------------------------------


@router.post("/scenarios/{scenario_id}/evacuation/configure", response_model=EvacuationDiagnosticsResponse)
async def configure_evacuation(
    scenario_id: str,
    payload: EvacuationConfigureRequest,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationDiagnosticsResponse:
    try:
        return evac.configure(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/evacuation/assess-roads", response_model=EvacuationRoadAssessmentResponse)
async def assess_evacuation_roads(
    scenario_id: str,
    payload: EvacuationAssessRoadsRequest | None = None,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationRoadAssessmentResponse:
    try:
        return evac.assess_roads(scenario_id, _active_road_graph(), payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/evacuation/closures", response_model=EvacuationRoadAssessmentResponse)
async def update_evacuation_closures(
    scenario_id: str,
    payload: EvacuationClosuresRequest,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationRoadAssessmentResponse:
    try:
        return evac.update_closures(scenario_id, payload, _active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/evacuation/roads", response_model=EvacuationRoadAssessmentResponse)
async def read_evacuation_roads(
    scenario_id: str,
    status_filter: RoadStatus | None = Query(default=None, alias="status"),
    max_edges: int = Query(default=250, ge=1, le=2000),
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationRoadAssessmentResponse:
    try:
        return evac.get_roads(scenario_id, status_filter=status_filter, max_edges=max_edges, graph=_active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/evacuation/diagnostics", response_model=EvacuationDiagnosticsResponse)
async def read_evacuation_diagnostics(
    scenario_id: str,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationDiagnosticsResponse:
    try:
        return evac.get_diagnostics(scenario_id, graph=_active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Step 6.5.2: Evacuation Demand, Shelters, Facility Candidates & Road Snapping
# ---------------------------------------------------------------------------


@router.post("/scenarios/{scenario_id}/evacuation/demand", response_model=EvacuationDemandResponse)
async def set_evacuation_demand(
    scenario_id: str,
    payload: EvacuationDemandRequest,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationDemandResponse:
    try:
        return evac.set_demand(scenario_id, payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/evacuation/demand", response_model=EvacuationDemandResponse)
async def read_evacuation_demand(
    scenario_id: str,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationDemandResponse:
    try:
        return evac.get_demand(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/evacuation/shelters", response_model=EvacuationSheltersResponse)
async def set_evacuation_shelters(
    scenario_id: str,
    payload: EvacuationSheltersRequest,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationSheltersResponse:
    try:
        return evac.set_shelters(scenario_id, payload, _active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/scenarios/{scenario_id}/evacuation/shelters", response_model=EvacuationSheltersResponse)
async def read_evacuation_shelters(
    scenario_id: str,
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationSheltersResponse:
    try:
        return evac.get_shelters(scenario_id, graph=_active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/scenarios/{scenario_id}/evacuation/facilities/candidates",
    response_model=EvacuationFacilityCandidatesResponse,
)
async def read_evacuation_facility_candidates(
    scenario_id: str,
    max_items: int = Query(default=MAX_FACILITY_CANDIDATES, ge=1, le=MAX_FACILITY_CANDIDATES),
    evac: EvacuationFoundationService = Depends(_evac),
) -> EvacuationFacilityCandidatesResponse:
    try:
        return evac.get_facility_candidates(scenario_id, max_items=max_items)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/scenarios/{scenario_id}/evacuation/snap", response_model=SnapResult)
async def snap_evacuation_coordinate(
    scenario_id: str,
    payload: SnapRequest,
    evac: EvacuationFoundationService = Depends(_evac),
) -> SnapResult:
    try:
        return evac.snap_coordinate(scenario_id, payload, _active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Step 6.5.3: Multi-Destination Evacuation Route Allocation
# ---------------------------------------------------------------------------


@router.post(
    "/scenarios/{scenario_id}/evacuation/allocation/validate",
    response_model=AllocationValidationResponse,
)
async def validate_evacuation_allocation(
    scenario_id: str,
    payload: AllocationRunRequest | None = None,
    evac: EvacuationFoundationService = Depends(_evac),
) -> AllocationValidationResponse:
    try:
        return evac.validate_allocation(
            scenario_id, _active_road_graph(), payload.policy if payload else None
        )
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/scenarios/{scenario_id}/evacuation/allocation/run",
    response_model=AllocationResultResponse,
)
async def run_evacuation_allocation(
    scenario_id: str,
    payload: AllocationRunRequest | None = None,
    evac: EvacuationFoundationService = Depends(_evac),
) -> AllocationResultResponse:
    try:
        return evac.run_allocation(scenario_id, _active_road_graph(), payload)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/scenarios/{scenario_id}/evacuation/allocation",
    response_model=AllocationResultResponse,
)
async def read_evacuation_allocation(
    scenario_id: str,
    evac: EvacuationFoundationService = Depends(_evac),
) -> AllocationResultResponse:
    try:
        return evac.get_allocation(scenario_id, graph=_active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/scenarios/{scenario_id}/evacuation/allocation/routes",
    response_model=AllocationRoutesResponse,
)
async def read_evacuation_allocation_routes(
    scenario_id: str,
    max_routes: int = Query(default=500, ge=1, le=2000),
    evac: EvacuationFoundationService = Depends(_evac),
) -> AllocationRoutesResponse:
    try:
        return evac.get_allocation_routes(scenario_id, graph=_active_road_graph(), max_routes=max_routes)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get(
    "/scenarios/{scenario_id}/evacuation/allocation/diagnostics",
    response_model=AllocationDiagnosticsResponse,
)
async def read_evacuation_allocation_diagnostics(
    scenario_id: str,
    evac: EvacuationFoundationService = Depends(_evac),
) -> AllocationDiagnosticsResponse:
    try:
        return evac.get_allocation_diagnostics(scenario_id, graph=_active_road_graph())
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.delete(
    "/scenarios/{scenario_id}/evacuation/allocation",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def clear_evacuation_allocation(
    scenario_id: str,
    evac: EvacuationFoundationService = Depends(_evac),
) -> None:
    try:
        evac.clear_allocation(scenario_id)
    except ScenarioNotFoundError as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Step 6.5.4: Evacuation Simulation & Analytics
# Plain `def` handlers: stepping is CPU-bound, so FastAPI runs it off the event loop.
# ---------------------------------------------------------------------------

_SIM = "/scenarios/{scenario_id}/evacuation/simulation"


def _sim_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (ScenarioNotFoundError, InvalidTransitionError, ResourceLimitError) as exc:
        _handle_err(exc)
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(_SIM + "/validate")
def validate_evacuation_simulation(
    scenario_id: str,
    payload: SimulationConfig | None = None,
    sim: EvacuationSimulationService = Depends(_evac_sim),
) -> dict:
    return _sim_call(sim.validate, scenario_id, _active_road_graph(), payload)


@router.post(_SIM + "/configure")
def configure_evacuation_simulation(
    scenario_id: str,
    payload: SimulationConfig | None = None,
    sim: EvacuationSimulationService = Depends(_evac_sim),
) -> dict:
    return _sim_call(sim.configure, scenario_id, _active_road_graph(), payload)


@router.post(_SIM + "/start")
def start_evacuation_simulation(scenario_id: str, sim: EvacuationSimulationService = Depends(_evac_sim)) -> dict:
    return _sim_call(sim.start, scenario_id, _active_road_graph())


@router.post(_SIM + "/pause")
def pause_evacuation_simulation(scenario_id: str, sim: EvacuationSimulationService = Depends(_evac_sim)) -> dict:
    return _sim_call(sim.pause, scenario_id, _active_road_graph())


@router.post(_SIM + "/resume")
def resume_evacuation_simulation(scenario_id: str, sim: EvacuationSimulationService = Depends(_evac_sim)) -> dict:
    return _sim_call(sim.resume, scenario_id, _active_road_graph())


@router.post(_SIM + "/step")
def step_evacuation_simulation(
    scenario_id: str,
    payload: SimulationStepRequest | None = None,
    sim: EvacuationSimulationService = Depends(_evac_sim),
) -> dict:
    return _sim_call(sim.step, scenario_id, _active_road_graph(), payload)


@router.post(_SIM + "/reset")
def reset_evacuation_simulation(scenario_id: str, sim: EvacuationSimulationService = Depends(_evac_sim)) -> dict:
    return _sim_call(sim.reset, scenario_id, _active_road_graph())


@router.post(_SIM + "/stop")
def stop_evacuation_simulation(scenario_id: str, sim: EvacuationSimulationService = Depends(_evac_sim)) -> dict:
    return _sim_call(sim.stop, scenario_id, _active_road_graph())


@router.get(_SIM + "/state")
def read_evacuation_simulation_state(
    scenario_id: str,
    max_vehicles: int = Query(default=0, ge=0, le=2000),
    sim: EvacuationSimulationService = Depends(_evac_sim),
) -> dict:
    return _sim_call(sim.state, scenario_id, _active_road_graph(), max_vehicles=max_vehicles)


@router.get(_SIM + "/events")
def read_evacuation_simulation_events(
    scenario_id: str,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=2000),
    sim: EvacuationSimulationService = Depends(_evac_sim),
) -> dict:
    return _sim_call(sim.events, scenario_id, _active_road_graph(), after_seq=after_seq, limit=limit)


@router.get(_SIM + "/analytics")
def read_evacuation_simulation_analytics(
    scenario_id: str, sim: EvacuationSimulationService = Depends(_evac_sim)
) -> dict:
    return _sim_call(sim.analytics, scenario_id, _active_road_graph())


@router.get(_SIM + "/diagnostics")
def read_evacuation_simulation_diagnostics(
    scenario_id: str, sim: EvacuationSimulationService = Depends(_evac_sim)
) -> dict:
    return _sim_call(sim.diagnostics, scenario_id, _active_road_graph())
