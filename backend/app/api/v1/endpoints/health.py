"""Health and diagnostics endpoints."""

from fastapi import APIRouter, Depends

from app.api.deps import get_health_service
from app.database.session import DatabaseManager, get_database_manager
from app.schemas.health import DatabaseHealth, HealthResponse
from app.services.health_service import HealthService

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=HealthResponse, summary="Overall system health")
async def read_health(
    health_service: HealthService = Depends(get_health_service),
) -> HealthResponse:
    """Return backend, database/PostGIS, local Ollama, and geography configuration status."""
    return await health_service.get_health()


@router.get("/database", response_model=DatabaseHealth, summary="Database & PostGIS health")
async def read_database_health(
    db_manager: DatabaseManager = Depends(get_database_manager),
) -> DatabaseHealth:
    """Check PostgreSQL connectivity and PostGIS availability without throwing."""
    return db_manager.check_health()
