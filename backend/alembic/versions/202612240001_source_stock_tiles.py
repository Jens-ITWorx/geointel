"""Add the stored source stock (GRB tiles on a fixed EPSG:31370 grid).

A tile row holds the receipt of one fetched grid cell; its objects are kept
once, unclipped, in ``source_stock_features``. Both tables can be rebuilt
from the source, so the pre-deploy backup leaves their data out.
"""

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects.postgresql import UUID

revision = "202612240001"
down_revision = "202612020001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "source_stock_tiles",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("product_key", sa.String(40), nullable=False),
        sa.Column("cell_id", sa.String(40), nullable=False),
        sa.Column("cell_size_m", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_version", sa.String(40), nullable=True),
        sa.Column("feature_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("response_size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("request_bbox_epsg4326", sa.JSON(), nullable=True),
        sa.Column("request_urls", sa.JSON(), nullable=True),
        sa.Column("response_sha256", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(120), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('ready', 'failed')", name="ck_source_stock_tiles_status"),
        sa.UniqueConstraint("provider", "product_key", "cell_id", name="uq_source_stock_tile_cell"),
    )
    op.create_index(
        "ix_source_stock_tiles_refresh", "source_stock_tiles", ["provider", "product_key", "fetched_at"]
    )
    op.create_table(
        "source_stock_features",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tile_id",
            UUID(as_uuid=True),
            sa.ForeignKey("source_stock_tiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("collection", sa.String(40), nullable=False),
        sa.Column("feature_id", sa.String(255), nullable=False),
        sa.Column("properties_json", sa.JSON(), nullable=True),
        sa.Column("geometry", Geometry("Geometry", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_source_stock_features_tile", "source_stock_features", ["tile_id"])
    op.create_index(
        "ix_source_stock_features_geometry", "source_stock_features", ["geometry"], postgresql_using="gist"
    )


def downgrade() -> None:
    op.drop_index("ix_source_stock_features_geometry", table_name="source_stock_features")
    op.drop_index("ix_source_stock_features_tile", table_name="source_stock_features")
    op.drop_table("source_stock_features")
    op.drop_index("ix_source_stock_tiles_refresh", table_name="source_stock_tiles")
    op.drop_table("source_stock_tiles")
