"""Add buildings, infrastructure_features, and sync_regions with PostGIS GIST indexes.

Revision ID: 0002_buildings_and_infrastructure
Revises: 0001_initial_project_metadata
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_buildings_and_infrastructure"
down_revision: Union[str, None] = "0001_initial_project_metadata"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    if is_postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    json_type = postgresql.JSONB(astext_type=sa.Text()) if is_postgres else sa.JSON()

    op.create_table(
        "buildings",
        sa.Column("id", postgresql.UUID(as_uuid=True) if is_postgres else sa.String(36), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False),
        sa.Column("osm_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("building_type", sa.String(length=80), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("height_m", sa.Float(), nullable=False),
        sa.Column("height_source", sa.String(length=48), nullable=False),
        sa.Column("height_quality", sa.String(length=24), nullable=False),
        sa.Column("levels", sa.Integer(), nullable=True),
        sa.Column("levels_quality", sa.String(length=24), nullable=True),
        sa.Column("roof_info", json_type, nullable=False),
        sa.Column("center_lat", sa.Float(), nullable=False),
        sa.Column("center_lon", sa.Float(), nullable=False),
        sa.Column("geojson", json_type, nullable=False),
        sa.Column("tags", json_type, nullable=False),
        sa.Column("attribution", sa.String(length=255), nullable=False),
        sa.Column("last_fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "osm_id", name="uq_buildings_source_osm_id"),
    )
    op.create_index("ix_buildings_category", "buildings", ["category"])
    op.create_index("ix_buildings_center_lat_lon", "buildings", ["center_lat", "center_lon"])

    op.create_table(
        "infrastructure_features",
        sa.Column("id", postgresql.UUID(as_uuid=True) if is_postgres else sa.String(36), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False),
        sa.Column("osm_type", sa.String(length=16), nullable=False),
        sa.Column("osm_id", sa.BigInteger(), nullable=False),
        sa.Column("layer", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("feature_class", sa.String(length=80), nullable=True),
        sa.Column("geometry_type", sa.String(length=24), nullable=False),
        sa.Column("surface", sa.String(length=80), nullable=True),
        sa.Column("lanes", sa.Integer(), nullable=True),
        sa.Column("maxspeed", sa.String(length=48), nullable=True),
        sa.Column("oneway", sa.String(length=24), nullable=True),
        sa.Column("is_bridge", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_tunnel", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("railway_usage", sa.String(length=64), nullable=True),
        sa.Column("electrified", sa.String(length=48), nullable=True),
        sa.Column("data_quality", sa.String(length=24), nullable=False),
        sa.Column("center_lat", sa.Float(), nullable=False),
        sa.Column("center_lon", sa.Float(), nullable=False),
        sa.Column("geojson", json_type, nullable=False),
        sa.Column("tags", json_type, nullable=False),
        sa.Column("attribution", sa.String(length=255), nullable=False),
        sa.Column("last_fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source",
            "osm_type",
            "osm_id",
            "layer",
            name="uq_infra_source_osm_layer",
        ),
    )
    op.create_index("ix_infra_layer_category", "infrastructure_features", ["layer", "category"])
    op.create_index(
        "ix_infra_center_lat_lon",
        "infrastructure_features",
        ["center_lat", "center_lon"],
    )

    op.create_table(
        "sync_regions",
        sa.Column("id", postgresql.UUID(as_uuid=True) if is_postgres else sa.String(36), nullable=False),
        sa.Column("south", sa.Float(), nullable=False),
        sa.Column("west", sa.Float(), nullable=False),
        sa.Column("north", sa.Float(), nullable=False),
        sa.Column("east", sa.Float(), nullable=False),
        sa.Column("area_km2", sa.Float(), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("building_count", sa.Integer(), nullable=False),
        sa.Column("infrastructure_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sync_regions_bbox", "sync_regions", ["south", "west", "north", "east"])

    # Real PostGIS geometry columns (SRID 4326) and GIST spatial indexes on PostgreSQL.
    if is_postgres:
        op.execute("ALTER TABLE buildings ADD COLUMN geom geometry(Polygon, 4326)")
        op.execute("CREATE INDEX ix_buildings_geom_gist ON buildings USING GIST (geom)")
        op.execute("ALTER TABLE infrastructure_features ADD COLUMN geom geometry(Geometry, 4326)")
        op.execute(
            "CREATE INDEX ix_infrastructure_features_geom_gist "
            "ON infrastructure_features USING GIST (geom)"
        )
        op.execute("ALTER TABLE sync_regions ADD COLUMN geom geometry(Polygon, 4326)")
        op.execute("CREATE INDEX ix_sync_regions_geom_gist ON sync_regions USING GIST (geom)")


def downgrade() -> None:
    op.drop_index("ix_sync_regions_bbox", table_name="sync_regions")
    op.drop_table("sync_regions")
    op.drop_index("ix_infra_center_lat_lon", table_name="infrastructure_features")
    op.drop_index("ix_infra_layer_category", table_name="infrastructure_features")
    op.drop_table("infrastructure_features")
    op.drop_index("ix_buildings_center_lat_lon", table_name="buildings")
    op.drop_index("ix_buildings_category", table_name="buildings")
    op.drop_table("buildings")
