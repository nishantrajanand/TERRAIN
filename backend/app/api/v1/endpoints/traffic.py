"""FastAPI endpoints for Step 4: Traffic Intelligence & Simulation."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.config import Settings, get_settings
from app.schemas.traffic import (
    RouteRequest,
    RouteResponse,
    SimulationStartRequest,
    SimulationStateResponse,
    SimulationStepRequest,
    TrafficAIQueryRequest,
    TrafficAIQueryResponse,
    TrafficAnalyticsResponse,
    TrafficNetworkBuildRequest,
    TrafficNetworkSummary,
    TrafficStatusResponse,
)
from app.traffic.ai_tools import answer_traffic_query
from app.traffic.manager import TrafficManager, get_traffic_manager

router = APIRouter(prefix="/traffic", tags=["Traffic"])


@router.get("/status", response_model=TrafficStatusResponse, summary="Traffic engine & SUMO status")
async def read_traffic_status(
    manager: TrafficManager = Depends(get_traffic_manager),
) -> TrafficStatusResponse:
    return manager.get_status()


@router.post("/network/build", response_model=TrafficNetworkSummary, summary="Build directed road graph")
async def build_traffic_network(
    payload: TrafficNetworkBuildRequest,
    manager: TrafficManager = Depends(get_traffic_manager),
) -> TrafficNetworkSummary:
    return await asyncio.to_thread(manager.build_network, payload)


@router.get("/network/summary", response_model=TrafficNetworkSummary, summary="Active road graph summary")
async def read_traffic_network_summary(
    manager: TrafficManager = Depends(get_traffic_manager),
) -> TrafficNetworkSummary:
    return manager.get_network_summary()


@router.post("/route", response_model=RouteResponse, summary="Compute directed A* route")
async def compute_traffic_route(
    payload: RouteRequest,
    manager: TrafficManager = Depends(get_traffic_manager),
) -> RouteResponse:
    return await asyncio.to_thread(manager.compute_route, payload)


@router.post("/simulation/start", response_model=SimulationStateResponse, summary="Start deterministic simulation")
async def start_traffic_simulation(
    payload: SimulationStartRequest,
    manager: TrafficManager = Depends(get_traffic_manager),
) -> SimulationStateResponse:
    try:
        return await asyncio.to_thread(manager.start_simulation, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post("/simulation/pause", response_model=SimulationStateResponse, summary="Pause simulation")
async def pause_traffic_simulation(
    manager: TrafficManager = Depends(get_traffic_manager),
) -> SimulationStateResponse:
    return manager.pause_simulation()


@router.post("/simulation/resume", response_model=SimulationStateResponse, summary="Resume simulation")
async def resume_traffic_simulation(
    manager: TrafficManager = Depends(get_traffic_manager),
) -> SimulationStateResponse:
    return manager.resume_simulation()


@router.post("/simulation/stop", response_model=SimulationStateResponse, summary="Stop simulation")
async def stop_traffic_simulation(
    manager: TrafficManager = Depends(get_traffic_manager),
) -> SimulationStateResponse:
    return manager.stop_simulation()


@router.post("/simulation/step", response_model=SimulationStateResponse, summary="Advance simulation steps")
async def step_traffic_simulation(
    payload: SimulationStepRequest,
    manager: TrafficManager = Depends(get_traffic_manager),
) -> SimulationStateResponse:
    return await asyncio.to_thread(manager.step_simulation, payload.steps)


@router.post("/simulation/reset", response_model=SimulationStateResponse, summary="Reset simulation state")
async def reset_traffic_simulation(
    manager: TrafficManager = Depends(get_traffic_manager),
) -> SimulationStateResponse:
    return manager.reset_simulation()


@router.get("/simulation/state", response_model=SimulationStateResponse, summary="Get live simulation snapshot")
async def read_traffic_simulation_state(
    include_routes: bool = Query(default=False),
    manager: TrafficManager = Depends(get_traffic_manager),
) -> SimulationStateResponse:
    return manager.get_simulation_state(include_route_geometry=include_routes)


@router.get("/analytics", response_model=TrafficAnalyticsResponse, summary="Get simulation analytics & history")
async def read_traffic_analytics(
    manager: TrafficManager = Depends(get_traffic_manager),
) -> TrafficAnalyticsResponse:
    return manager.get_analytics()


@router.post("/ai/query", response_model=TrafficAIQueryResponse, summary="Grounded local AI traffic query")
async def query_traffic_ai(
    payload: TrafficAIQueryRequest,
    manager: TrafficManager = Depends(get_traffic_manager),
    settings: Settings = Depends(get_settings),
) -> TrafficAIQueryResponse:
    return await answer_traffic_query(
        manager, settings, payload.prompt, use_ollama=payload.use_ollama
    )
