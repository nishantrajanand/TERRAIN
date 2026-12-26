"""Resilient SQLAlchemy engine and session management for PostgreSQL/PostGIS."""

from __future__ import annotations

import logging
from collections.abc import Generator

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.schemas.health import DatabaseHealth

logger = logging.getLogger("mirror.database")


class DatabaseManager:
    """Lazy database engine wrapper that allows TERRAIN to boot without PostgreSQL."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None

    @property
    def is_configured(self) -> bool:
        return self._settings.is_database_configured

    def get_engine(self) -> Engine | None:
        if not self.is_configured:
            return None
        if self._engine is None:
            url = self._settings.get_database_url()
            if url is None:
                return None
            connect_args: dict[str, object] = {}
            url_str = str(url)
            if url_str.startswith("postgresql"):
                connect_args["connect_timeout"] = self._settings.database_connect_timeout_seconds
            self._engine = create_engine(
                url,
                pool_pre_ping=True,
                future=True,
                connect_args=connect_args,
            )
            self._session_factory = sessionmaker(
                bind=self._engine,
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )
        return self._engine

    def get_session(self) -> Generator[Session, None, None]:
        engine = self.get_engine()
        if engine is None or self._session_factory is None:
            raise RuntimeError("Database is not configured.")
        session = self._session_factory()
        try:
            yield session
        finally:
            session.close()

    def check_health(self) -> DatabaseHealth:
        """Probe database connectivity and PostGIS availability without raising."""
        if not self.is_configured:
            return DatabaseHealth(
                status="not_configured",
                configured=False,
                connected=False,
                target=None,
                postgis_available=False,
                postgis_version=None,
                message=(
                    "PostgreSQL is not configured. Set POSTGRES_HOST, POSTGRES_DB, "
                    "POSTGRES_USER, and POSTGRES_PASSWORD (or DATABASE_URL) in .env."
                ),
            )

        target = self._settings.masked_database_target
        try:
            engine = self.get_engine()
            if engine is None:
                return DatabaseHealth(
                    status="not_configured",
                    configured=False,
                    connected=False,
                    target=target,
                    message="Database URL could not be constructed from settings.",
                )

            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
                postgis_version: str | None = None
                postgis_available = False
                try:
                    result = connection.execute(
                        text("SELECT PostGIS_Version()")
                    ).scalar_one_or_none()
                    if result:
                        postgis_available = True
                        postgis_version = str(result)
                except SQLAlchemyError:
                    # Database reachable, but PostGIS extension is not installed/enabled yet.
                    postgis_available = False
                    postgis_version = None

            if postgis_available:
                return DatabaseHealth(
                    status="ok",
                    configured=True,
                    connected=True,
                    target=target,
                    postgis_available=True,
                    postgis_version=postgis_version,
                    message="Connected to PostgreSQL with PostGIS enabled.",
                )

            return DatabaseHealth(
                status="degraded",
                configured=True,
                connected=True,
                target=target,
                postgis_available=False,
                postgis_version=None,
                message=(
                    "Connected to PostgreSQL, but PostGIS extension is not enabled. "
                    "Run 'CREATE EXTENSION IF NOT EXISTS postgis;' on the target database."
                ),
            )
        except Exception as exc:
            logger.warning("Database health check failed for %s: %s", target, exc)
            return DatabaseHealth(
                status="unavailable",
                configured=True,
                connected=False,
                target=target,
                postgis_available=False,
                postgis_version=None,
                message=(
                    "Unable to connect to PostgreSQL. Verify the server is running and "
                    "credentials in .env are correct."
                ),
            )

    def dispose(self) -> None:
        if self._engine is not None:
            self._engine.dispose()
            self._engine = None
            self._session_factory = None


_default_manager: DatabaseManager | None = None


def get_database_manager() -> DatabaseManager:
    global _default_manager
    if _default_manager is None:
        _default_manager = DatabaseManager(get_settings())
    return _default_manager
