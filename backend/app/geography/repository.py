"""Transactional repository for Buildings & Infrastructure persistence (PostGIS + SQLite tests)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.session import DatabaseManager
from app.models.geography import BuildingRecord, InfrastructureRecord, SyncRegionRecord
from app.schemas.geography import (
    AreaDataResponse,
    BoundingBox,
    BuildingFeature,
    BuildingListResponse,
    DatabaseSyncSummary,
    GeographySummaryResponse,
    InfrastructureListResponse,
    VectorFeature,
)

logger = logging.getLogger("mirror.geography.repository")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _building_to_geojson(b: BuildingFeature) -> dict[str, Any]:
    ring = [[lon, lat] for lon, lat in b.polygon]
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def _vector_to_geojson(f: VectorFeature) -> dict[str, Any]:
    if f.geometry_type == "Point":
        lon, lat = f.coordinates[0]
        return {"type": "Point", "coordinates": [lon, lat]}
    if f.geometry_type == "Polygon":
        ring = [[lon, lat] for lon, lat in f.coordinates]
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        return {"type": "Polygon", "coordinates": [ring]}
    return {"type": "LineString", "coordinates": [[lon, lat] for lon, lat in f.coordinates]}


def _vector_center(f: VectorFeature) -> tuple[float, float]:
    if not f.coordinates:
        return (0.0, 0.0)
    mid = f.coordinates[len(f.coordinates) // 2]
    return (round(mid[1], 6), round(mid[0], 6))


def _record_to_building(row: BuildingRecord) -> BuildingFeature:
    coords_raw = row.geojson.get("coordinates", [[]]) if isinstance(row.geojson, dict) else [[]]
    ring = [(float(p[0]), float(p[1])) for p in (coords_raw[0] if coords_raw else [])]
    return BuildingFeature(
        id=f"building:{row.osm_id}",
        osm_id=row.osm_id,
        name=row.name,
        category=row.category,
        building_type=row.building_type,
        address=row.address,
        polygon=ring,
        center=(row.center_lon, row.center_lat),
        height_m=row.height_m,
        height_source=row.height_source,  # type: ignore[arg-type]
        height_quality=row.height_quality,  # type: ignore[arg-type]
        levels=row.levels,
        levels_quality=row.levels_quality,  # type: ignore[arg-type]
        roof_info=row.roof_info or {},
        source=row.source,
        attribution=row.attribution,
        last_fetched_at=row.last_fetched_at,
        tags=row.tags or {},
    )


def _record_to_vector(row: InfrastructureRecord) -> VectorFeature:
    geom_type = row.geometry_type
    coords: list[tuple[float, float]] = []
    if isinstance(row.geojson, dict):
        raw = row.geojson.get("coordinates")
        if geom_type == "Point" and isinstance(raw, list) and len(raw) == 2:
            coords = [(float(raw[0]), float(raw[1]))]
        elif geom_type == "Polygon" and isinstance(raw, list) and raw:
            coords = [(float(p[0]), float(p[1])) for p in raw[0]]
        elif isinstance(raw, list):
            coords = [(float(p[0]), float(p[1])) for p in raw]

    return VectorFeature(
        id=f"{row.layer}:{row.osm_type}:{row.osm_id}",
        osm_id=row.osm_id,
        osm_type=row.osm_type,  # type: ignore[arg-type]
        layer=row.layer,  # type: ignore[arg-type]
        category=row.category,
        geometry_type=geom_type,  # type: ignore[arg-type]
        coordinates=coords,
        name=row.name,
        feature_class=row.feature_class,
        surface=row.surface,
        lanes=row.lanes,
        maxspeed=row.maxspeed,
        oneway=row.oneway,
        is_bridge=row.is_bridge,
        is_tunnel=row.is_tunnel,
        railway_usage=row.railway_usage,
        electrified=row.electrified,
        quality=row.data_quality,  # type: ignore[arg-type]
        source=row.source,
        attribution=row.attribution,
        last_fetched_at=row.last_fetched_at,
        tags=row.tags or {},
    )


class GeographyRepository:
    """Handles transactional PostGIS upserts, deduplication, refresh, and spatial queries."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db_manager = db_manager

    def upsert_area_data(self, area: AreaDataResponse) -> DatabaseSyncSummary:
        if not self._db_manager.is_configured:
            return DatabaseSyncSummary(
                status="not_configured",
                persisted=False,
                message="PostgreSQL/PostGIS is not configured. Data was NOT saved to the database.",
            )

        engine = self._db_manager.get_engine()
        if engine is None:
            return DatabaseSyncSummary(
                status="unavailable",
                persisted=False,
                message="Database engine is unavailable. Data was NOT saved to the database.",
            )

        is_postgres = engine.dialect.name == "postgresql"
        b_inserted = b_updated = i_inserted = i_updated = 0
        fetched_at = area.last_fetched_at or _utcnow()

        try:
            session_gen = self._db_manager.get_session()
            session: Session = next(session_gen)
            try:
                # Upsert buildings (deduplicated by source + osm_id)
                for b in area.buildings:
                    geojson = _building_to_geojson(b)
                    existing = session.execute(
                        select(BuildingRecord).where(
                            BuildingRecord.source == b.source,
                            BuildingRecord.osm_id == b.osm_id,
                        )
                    ).scalar_one_or_none()
                    if existing is None:
                        rec = BuildingRecord(
                            source=b.source,
                            osm_id=b.osm_id,
                            name=b.name,
                            category=b.category,
                            building_type=b.building_type,
                            address=b.address,
                            height_m=b.height_m,
                            height_source=b.height_source,
                            height_quality=b.height_quality,
                            levels=b.levels,
                            levels_quality=b.levels_quality,
                            roof_info=b.roof_info,
                            center_lat=b.center[1],
                            center_lon=b.center[0],
                            geojson=geojson,
                            tags=b.tags,
                            attribution=b.attribution,
                            last_fetched_at=fetched_at,
                        )
                        session.add(rec)
                        session.flush()
                        rec_id = rec.id
                        b_inserted += 1
                    else:
                        existing.name = b.name
                        existing.category = b.category
                        existing.building_type = b.building_type
                        existing.address = b.address
                        existing.height_m = b.height_m
                        existing.height_source = b.height_source
                        existing.height_quality = b.height_quality
                        existing.levels = b.levels
                        existing.levels_quality = b.levels_quality
                        existing.roof_info = b.roof_info
                        existing.center_lat = b.center[1]
                        existing.center_lon = b.center[0]
                        existing.geojson = geojson
                        existing.tags = b.tags
                        existing.attribution = b.attribution
                        existing.last_fetched_at = fetched_at
                        rec_id = existing.id
                        b_updated += 1

                    if is_postgres:
                        session.execute(
                            text(
                                "UPDATE buildings SET geom = ST_SetSRID(ST_GeomFromGeoJSON(:gj), 4326) "
                                "WHERE id = :id"
                            ),
                            {"gj": json.dumps(geojson), "id": rec_id},
                        )

                # Upsert infrastructure features (deduplicated by source + osm_type + osm_id + layer)
                all_infra: list[VectorFeature] = [
                    *area.roads,
                    *area.railways,
                    *area.bridges,
                    *area.tunnels,
                    *area.parks,
                    *area.water,
                    *area.facilities,
                ]
                for f in all_infra:
                    geojson = _vector_to_geojson(f)
                    c_lat, c_lon = _vector_center(f)
                    existing_inf = session.execute(
                        select(InfrastructureRecord).where(
                            InfrastructureRecord.source == f.source,
                            InfrastructureRecord.osm_type == f.osm_type,
                            InfrastructureRecord.osm_id == f.osm_id,
                            InfrastructureRecord.layer == f.layer,
                        )
                    ).scalar_one_or_none()
                    if existing_inf is None:
                        irec = InfrastructureRecord(
                            source=f.source,
                            osm_type=f.osm_type,
                            osm_id=f.osm_id,
                            layer=f.layer,
                            category=f.category,
                            name=f.name,
                            feature_class=f.feature_class,
                            geometry_type=f.geometry_type,
                            surface=f.surface,
                            lanes=f.lanes,
                            maxspeed=f.maxspeed,
                            oneway=f.oneway,
                            is_bridge=f.is_bridge,
                            is_tunnel=f.is_tunnel,
                            railway_usage=f.railway_usage,
                            electrified=f.electrified,
                            data_quality=f.quality,
                            center_lat=c_lat,
                            center_lon=c_lon,
                            geojson=geojson,
                            tags=f.tags,
                            attribution=f.attribution,
                            last_fetched_at=fetched_at,
                        )
                        session.add(irec)
                        session.flush()
                        irec_id = irec.id
                        i_inserted += 1
                    else:
                        existing_inf.category = f.category
                        existing_inf.name = f.name
                        existing_inf.feature_class = f.feature_class
                        existing_inf.geometry_type = f.geometry_type
                        existing_inf.surface = f.surface
                        existing_inf.lanes = f.lanes
                        existing_inf.maxspeed = f.maxspeed
                        existing_inf.oneway = f.oneway
                        existing_inf.is_bridge = f.is_bridge
                        existing_inf.is_tunnel = f.is_tunnel
                        existing_inf.railway_usage = f.railway_usage
                        existing_inf.electrified = f.electrified
                        existing_inf.data_quality = f.quality
                        existing_inf.center_lat = c_lat
                        existing_inf.center_lon = c_lon
                        existing_inf.geojson = geojson
                        existing_inf.tags = f.tags
                        existing_inf.attribution = f.attribution
                        existing_inf.last_fetched_at = fetched_at
                        irec_id = existing_inf.id
                        i_updated += 1

                    if is_postgres:
                        session.execute(
                            text(
                                "UPDATE infrastructure_features "
                                "SET geom = ST_SetSRID(ST_GeomFromGeoJSON(:gj), 4326) "
                                "WHERE id = :id"
                            ),
                            {"gj": json.dumps(geojson), "id": irec_id},
                        )

                # Record sync region metadata
                sync_rec = SyncRegionRecord(
                    south=area.bbox.south,
                    west=area.bbox.west,
                    north=area.bbox.north,
                    east=area.bbox.east,
                    area_km2=area.area_km2,
                    provider=area.provider,
                    building_count=len(area.buildings),
                    infrastructure_count=len(all_infra),
                    status="ok",
                    last_synced_at=fetched_at,
                )
                session.add(sync_rec)
                session.flush()

                if is_postgres:
                    session.execute(
                        text(
                            "UPDATE sync_regions "
                            "SET geom = ST_MakeEnvelope(:w, :s, :e, :n, 4326) WHERE id = :id"
                        ),
                        {
                            "w": area.bbox.west,
                            "s": area.bbox.south,
                            "e": area.bbox.east,
                            "n": area.bbox.north,
                            "id": sync_rec.id,
                        },
                    )

                session.commit()
                return DatabaseSyncSummary(
                    status="saved",
                    persisted=True,
                    buildings_inserted=b_inserted,
                    buildings_updated=b_updated,
                    infrastructure_inserted=i_inserted,
                    infrastructure_updated=i_updated,
                    message=(
                        f"Saved to database: {b_inserted} new / {b_updated} updated buildings, "
                        f"{i_inserted} new / {i_updated} updated infrastructure features."
                    ),
                )
            except SQLAlchemyError as exc:
                session.rollback()
                logger.warning("Database sync failed: %s", exc)
                return DatabaseSyncSummary(
                    status="error",
                    persisted=False,
                    message="Failed to persist features to PostgreSQL. Verify migrations are applied.",
                )
            finally:
                session_gen.close()
        except Exception as exc:
            logger.warning("Database connection error during sync: %s", exc)
            return DatabaseSyncSummary(
                status="unavailable",
                persisted=False,
                message="PostgreSQL is unreachable. Data was NOT persisted to the database.",
            )

    def delete_area(self, bbox: BoundingBox) -> tuple[bool, int, int, str]:
        """Delete stored features intersecting bbox for clean refresh."""
        if not self._db_manager.is_configured:
            return False, 0, 0, "PostgreSQL/PostGIS is not configured."
        engine = self._db_manager.get_engine()
        if engine is None:
            return False, 0, 0, "Database engine is unavailable."

        is_postgres = engine.dialect.name == "postgresql"
        try:
            session_gen = self._db_manager.get_session()
            session: Session = next(session_gen)
            try:
                if is_postgres:
                    b_res = session.execute(
                        text(
                            "DELETE FROM buildings WHERE geom IS NOT NULL AND "
                            "ST_Intersects(geom, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"
                        ),
                        {"w": bbox.west, "s": bbox.south, "e": bbox.east, "n": bbox.north},
                    )
                    i_res = session.execute(
                        text(
                            "DELETE FROM infrastructure_features WHERE geom IS NOT NULL AND "
                            "ST_Intersects(geom, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"
                        ),
                        {"w": bbox.west, "s": bbox.south, "e": bbox.east, "n": bbox.north},
                    )
                    b_deleted = int(b_res.rowcount or 0)
                    i_deleted = int(i_res.rowcount or 0)
                else:
                    b_rows = session.execute(
                        select(BuildingRecord).where(
                            BuildingRecord.center_lat.between(bbox.south, bbox.north),
                            BuildingRecord.center_lon.between(bbox.west, bbox.east),
                        )
                    ).scalars().all()
                    i_rows = session.execute(
                        select(InfrastructureRecord).where(
                            InfrastructureRecord.center_lat.between(bbox.south, bbox.north),
                            InfrastructureRecord.center_lon.between(bbox.west, bbox.east),
                        )
                    ).scalars().all()
                    for r in b_rows:
                        session.delete(r)
                    for r in i_rows:
                        session.delete(r)
                    b_deleted = len(b_rows)
                    i_deleted = len(i_rows)
                session.commit()
                return True, b_deleted, i_deleted, f"Deleted {b_deleted} building(s) and {i_deleted} infrastructure feature(s)."
            except SQLAlchemyError as exc:
                session.rollback()
                logger.warning("Area delete failed: %s", exc)
                return False, 0, 0, "Failed to clear records in PostgreSQL."
            finally:
                session_gen.close()
        except Exception:
            return False, 0, 0, "PostgreSQL is unreachable."

    def list_buildings(
        self,
        *,
        bbox: BoundingBox | None = None,
        category: str | None = None,
        height_quality: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> BuildingListResponse:
        if not self._db_manager.is_configured:
            return BuildingListResponse(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                database_connected=False,
                message="PostgreSQL/PostGIS is not configured.",
            )
        engine = self._db_manager.get_engine()
        if engine is None:
            return BuildingListResponse(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                database_connected=False,
                message="Database engine is unavailable.",
            )

        is_postgres = engine.dialect.name == "postgresql"
        try:
            session_gen = self._db_manager.get_session()
            session: Session = next(session_gen)
            try:
                stmt = select(BuildingRecord)
                count_stmt = select(func.count()).select_from(BuildingRecord)
                if category:
                    stmt = stmt.where(BuildingRecord.category == category)
                    count_stmt = count_stmt.where(BuildingRecord.category == category)
                if height_quality:
                    stmt = stmt.where(BuildingRecord.height_quality == height_quality)
                    count_stmt = count_stmt.where(BuildingRecord.height_quality == height_quality)
                if bbox is not None:
                    if is_postgres:
                        spatial_filter = text(
                            "geom IS NOT NULL AND ST_Intersects(geom, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"
                        ).bindparams(w=bbox.west, s=bbox.south, e=bbox.east, n=bbox.north)
                        stmt = stmt.where(spatial_filter)
                        count_stmt = count_stmt.where(spatial_filter)
                    else:
                        stmt = stmt.where(
                            BuildingRecord.center_lat.between(bbox.south, bbox.north),
                            BuildingRecord.center_lon.between(bbox.west, bbox.east),
                        )
                        count_stmt = count_stmt.where(
                            BuildingRecord.center_lat.between(bbox.south, bbox.north),
                            BuildingRecord.center_lon.between(bbox.west, bbox.east),
                        )

                total = int(session.execute(count_stmt).scalar_one() or 0)
                rows = (
                    session.execute(
                        stmt.order_by(BuildingRecord.updated_at.desc()).limit(limit).offset(offset)
                    )
                    .scalars()
                    .all()
                )
                return BuildingListResponse(
                    items=[_record_to_building(r) for r in rows],
                    total=total,
                    limit=limit,
                    offset=offset,
                    database_connected=True,
                    message=f"Returned {len(rows)} of {total} building record(s).",
                )
            finally:
                session_gen.close()
        except Exception as exc:
            logger.warning("list_buildings failed: %s", exc)
            return BuildingListResponse(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                database_connected=False,
                message="Could not query buildings table.",
            )

    def get_building_by_osm_id(self, osm_id: int) -> tuple[bool, BuildingFeature | None, str]:
        if not self._db_manager.is_configured:
            return False, None, "PostgreSQL/PostGIS is not configured."
        try:
            session_gen = self._db_manager.get_session()
            session: Session = next(session_gen)
            try:
                row = session.execute(
                    select(BuildingRecord).where(BuildingRecord.osm_id == osm_id)
                ).scalar_one_or_none()
                if row is None:
                    return True, None, f"Building with OSM ID {osm_id} not found."
                return True, _record_to_building(row), "OK"
            finally:
                session_gen.close()
        except Exception:
            return False, None, "Database unreachable."

    def list_infrastructure(
        self,
        *,
        bbox: BoundingBox | None = None,
        layer: str | None = None,
        category: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> InfrastructureListResponse:
        if not self._db_manager.is_configured:
            return InfrastructureListResponse(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                database_connected=False,
                message="PostgreSQL/PostGIS is not configured.",
            )
        engine = self._db_manager.get_engine()
        if engine is None:
            return InfrastructureListResponse(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                database_connected=False,
                message="Database engine is unavailable.",
            )

        is_postgres = engine.dialect.name == "postgresql"
        try:
            session_gen = self._db_manager.get_session()
            session: Session = next(session_gen)
            try:
                stmt = select(InfrastructureRecord)
                count_stmt = select(func.count()).select_from(InfrastructureRecord)
                if layer:
                    stmt = stmt.where(InfrastructureRecord.layer == layer)
                    count_stmt = count_stmt.where(InfrastructureRecord.layer == layer)
                if category:
                    stmt = stmt.where(InfrastructureRecord.category == category)
                    count_stmt = count_stmt.where(InfrastructureRecord.category == category)
                if bbox is not None:
                    if is_postgres:
                        spatial_filter = text(
                            "geom IS NOT NULL AND ST_Intersects(geom, ST_MakeEnvelope(:w, :s, :e, :n, 4326))"
                        ).bindparams(w=bbox.west, s=bbox.south, e=bbox.east, n=bbox.north)
                        stmt = stmt.where(spatial_filter)
                        count_stmt = count_stmt.where(spatial_filter)
                    else:
                        stmt = stmt.where(
                            InfrastructureRecord.center_lat.between(bbox.south, bbox.north),
                            InfrastructureRecord.center_lon.between(bbox.west, bbox.east),
                        )
                        count_stmt = count_stmt.where(
                            InfrastructureRecord.center_lat.between(bbox.south, bbox.north),
                            InfrastructureRecord.center_lon.between(bbox.west, bbox.east),
                        )

                total = int(session.execute(count_stmt).scalar_one() or 0)
                rows = (
                    session.execute(
                        stmt.order_by(InfrastructureRecord.updated_at.desc())
                        .limit(limit)
                        .offset(offset)
                    )
                    .scalars()
                    .all()
                )
                return InfrastructureListResponse(
                    items=[_record_to_vector(r) for r in rows],
                    total=total,
                    limit=limit,
                    offset=offset,
                    database_connected=True,
                    message=f"Returned {len(rows)} of {total} infrastructure record(s).",
                )
            finally:
                session_gen.close()
        except Exception as exc:
            logger.warning("list_infrastructure failed: %s", exc)
            return InfrastructureListResponse(
                items=[],
                total=0,
                limit=limit,
                offset=offset,
                database_connected=False,
                message="Could not query infrastructure_features table.",
            )

    def get_infrastructure_by_osm_id(
        self, osm_id: int, *, layer: str | None = None
    ) -> tuple[bool, VectorFeature | None, str]:
        if not self._db_manager.is_configured:
            return False, None, "PostgreSQL/PostGIS is not configured."
        try:
            session_gen = self._db_manager.get_session()
            session: Session = next(session_gen)
            try:
                stmt = select(InfrastructureRecord).where(InfrastructureRecord.osm_id == osm_id)
                if layer:
                    stmt = stmt.where(InfrastructureRecord.layer == layer)
                row = session.execute(stmt).scalars().first()
                if row is None:
                    return True, None, f"Infrastructure feature with OSM ID {osm_id} not found."
                return True, _record_to_vector(row), "OK"
            finally:
                session_gen.close()
        except Exception:
            return False, None, "Database unreachable."

    def get_summary(self) -> GeographySummaryResponse:
        if not self._db_manager.is_configured:
            return GeographySummaryResponse(
                database_connected=False,
                message="PostgreSQL/PostGIS is not configured. Showing live/cached counts only.",
            )
        try:
            session_gen = self._db_manager.get_session()
            session: Session = next(session_gen)
            try:
                total_b = int(session.execute(select(func.count()).select_from(BuildingRecord)).scalar_one() or 0)
                total_i = int(
                    session.execute(select(func.count()).select_from(InfrastructureRecord)).scalar_one() or 0
                )
                b_cats = {
                    str(cat): int(cnt)
                    for cat, cnt in session.execute(
                        select(BuildingRecord.category, func.count()).group_by(BuildingRecord.category)
                    ).all()
                }
                real_h = int(
                    session.execute(
                        select(func.count())
                        .select_from(BuildingRecord)
                        .where(BuildingRecord.height_quality == "real")
                    ).scalar_one()
                    or 0
                )
                est_h = int(
                    session.execute(
                        select(func.count())
                        .select_from(BuildingRecord)
                        .where(BuildingRecord.height_quality == "estimated")
                    ).scalar_one()
                    or 0
                )
                i_layers = {
                    str(layer): int(cnt)
                    for layer, cnt in session.execute(
                        select(InfrastructureRecord.layer, func.count()).group_by(InfrastructureRecord.layer)
                    ).all()
                }
                i_cats = {
                    str(cat or "other"): int(cnt)
                    for cat, cnt in session.execute(
                        select(InfrastructureRecord.category, func.count()).group_by(InfrastructureRecord.category)
                    ).all()
                }
                last_sync = session.execute(
                    select(func.max(SyncRegionRecord.last_synced_at))
                ).scalar_one_or_none()
                region_count = int(
                    session.execute(select(func.count()).select_from(SyncRegionRecord)).scalar_one() or 0
                )
                return GeographySummaryResponse(
                    database_connected=True,
                    total_buildings=total_b,
                    total_infrastructure=total_i,
                    building_categories=dict(sorted(b_cats.items())),
                    infrastructure_layers=dict(sorted(i_layers.items())),
                    infrastructure_categories=dict(sorted(i_cats.items())),
                    real_height_buildings=real_h,
                    estimated_height_buildings=est_h,
                    last_synced_at=last_sync,
                    synced_regions_count=region_count,
                    message="Connected to PostgreSQL/PostGIS.",
                )
            finally:
                session_gen.close()
        except Exception as exc:
            logger.warning("get_summary failed: %s", exc)
            return GeographySummaryResponse(
                database_connected=False,
                message="Could not read geography summary from PostgreSQL.",
            )
