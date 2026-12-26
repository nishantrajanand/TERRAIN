"""Aggregated /api/v1 router."""

from fastapi import APIRouter

from app.api.v1.endpoints import ai, disaster, environment, geography, health, projects, traffic

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(ai.router)
api_router.include_router(geography.router)
api_router.include_router(projects.router)
api_router.include_router(traffic.router)
api_router.include_router(environment.router)
api_router.include_router(disaster.router)
