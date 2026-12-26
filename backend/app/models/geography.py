"""SQLAlchemy ORM models for persistent Buildings & Infrastructure storage (PostGIS-ready)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BuildingRecord(Base):
    """Persistent normalized building record linked to its PostGIS geometry column."""

    __tablename__ = "buildings"
    __table_args__ = (
        UniqueConstraint("source", "osm_id", name="uq_buildings_source_osm_id"),
        Index("ix_buildings_category", "category"),
        Index("ix_buildings_center_lat_lon", "center_lat", "center_lon"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(80), nullable=False, default="OpenStreetMap Overpass API")
    osm_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    building_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)

    height_m: Mapped[float] = mapped_column(Float, nullable=False)
    height_source: Mapped[str] = mapped_column(String(48), nullable=False)
    height_quality: Mapped[str] = mapped_column(String(24), nullable=False)
    levels: Mapped[int | None] = mapped_column(Integer, nullable=True)
    levels_quality: Mapped[str | None] = mapped_column(String(24), nullable=True)
    roof_info: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    center_lat: Mapped[float] = mapped_column(Float, nullable=False)
    center_lon: Mapped[float] = mapped_column(Float, nullable=False)
    geojson: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    tags: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    attribution: Mapped[str] = mapped_column(String(255), nullable=False, default="© OpenStreetMap contributors")

    last_fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class InfrastructureRecord(Base):
    """Persistent roads, railways, bridges, tunnels, parks, water, and facilities."""

    __tablename__ = "infrastructure_features"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "osm_type",
            "osm_id",
            "layer",
            name="uq_infra_source_osm_layer",
        ),
        Index("ix_infra_layer_category", "layer", "category"),
        Index("ix_infra_center_lat_lon", "center_lat", "center_lon"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(80), nullable=False, default="OpenStreetMap Overpass API")
    osm_type: Mapped[str] = mapped_column(String(16), nullable=False, default="way")
    osm_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    layer: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    feature_class: Mapped[str | None] = mapped_column(String(80), nullable=True)
    geometry_type: Mapped[str] = mapped_column(String(24), nullable=False)

    surface: Mapped[str | None] = mapped_column(String(80), nullable=True)
    lanes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    maxspeed: Mapped[str | None] = mapped_column(String(48), nullable=True)
    oneway: Mapped[str | None] = mapped_column(String(24), nullable=True)
    is_bridge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_tunnel: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    railway_usage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    electrified: Mapped[str | None] = mapped_column(String(48), nullable=True)
    data_quality: Mapped[str] = mapped_column(String(24), nullable=False, default="real")

    center_lat: Mapped[float] = mapped_column(Float, nullable=False)
    center_lon: Mapped[float] = mapped_column(Float, nullable=False)
    geojson: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    tags: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    attribution: Mapped[str] = mapped_column(String(255), nullable=False, default="© OpenStreetMap contributors")

    last_fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class SyncRegionRecord(Base):
    """Tracks synced geographic bounding boxes and freshness metadata."""

    __tablename__ = "sync_regions"
    __table_args__ = (
        Index("ix_sync_regions_bbox", "south", "west", "north", "east"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    south: Mapped[float] = mapped_column(Float, nullable=False)
    west: Mapped[float] = mapped_column(Float, nullable=False)
    north: Mapped[float] = mapped_column(Float, nullable=False)
    east: Mapped[float] = mapped_column(Float, nullable=False)
    area_km2: Mapped[float] = mapped_column(Float, nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="overpass")
    building_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    infrastructure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ok")
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
