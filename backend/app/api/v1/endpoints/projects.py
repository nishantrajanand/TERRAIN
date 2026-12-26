"""Project metadata endpoints."""

from fastapi import APIRouter, Depends

from app.api.deps import get_project_service
from app.schemas.project import ProjectListResponse
from app.services.project_service import ProjectService

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.get("", response_model=ProjectListResponse, summary="List project metadata")
async def list_projects(
    project_service: ProjectService = Depends(get_project_service),
) -> ProjectListResponse:
    """Return real projects stored in PostgreSQL, or an empty graceful state if offline."""
    return project_service.list_projects()
