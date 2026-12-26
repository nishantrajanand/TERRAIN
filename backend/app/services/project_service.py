"""Project metadata service (never fabricates fake project/city records)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.database.session import DatabaseManager
from app.models.project import Project
from app.schemas.project import ProjectListResponse, ProjectRead


class ProjectService:
    """Reads real project metadata records from PostgreSQL when available."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db_manager = db_manager

    def list_projects(self) -> ProjectListResponse:
        if not self._db_manager.is_configured:
            return ProjectListResponse(
                projects=[],
                database_connected=False,
                message="PostgreSQL is not configured. No projects loaded.",
            )

        engine = self._db_manager.get_engine()
        if engine is None:
            return ProjectListResponse(
                projects=[],
                database_connected=False,
                message="Database engine is unavailable.",
            )

        try:
            session_gen = self._db_manager.get_session()
            session = next(session_gen)
            try:
                rows = session.execute(select(Project).order_by(Project.created_at.desc())).scalars().all()
                projects = [ProjectRead.model_validate(row) for row in rows]
            finally:
                session_gen.close()
        except SQLAlchemyError:
            return ProjectListResponse(
                projects=[],
                database_connected=False,
                message="Could not query projects table. Verify PostgreSQL is running and migrations are applied.",
            )

        if not projects:
            return ProjectListResponse(
                projects=[],
                database_connected=True,
                message="Connected to PostgreSQL. No projects have been created yet.",
            )

        return ProjectListResponse(
            projects=projects,
            database_connected=True,
            message=f"Loaded {len(projects)} project(s).",
        )
