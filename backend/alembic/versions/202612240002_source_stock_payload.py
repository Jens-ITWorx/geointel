"""Add a compact payload to the source stock tiles.

A tile's objects become one compressed value instead of one row each. The
stock job converts the existing tiles in the background and empties
``source_stock_features`` afterwards, so this migration only adds a column.
"""

import sqlalchemy as sa
from alembic import op

revision = "202612240002"
down_revision = "202612240001"
branch_labels = None
depends_on = None

# Read by scripts/alembic_source_head.py: the pre-deploy backup may leave the
# storage copy out, because this migration only changes the database.
touches_storage = False


def upgrade() -> None:
    op.add_column("source_stock_tiles", sa.Column("payload", sa.LargeBinary(), nullable=True))
    # The payload is already compressed.
    op.execute("ALTER TABLE source_stock_tiles ALTER COLUMN payload SET STORAGE EXTERNAL")


def downgrade() -> None:
    # Tiles without rows would read back as incomplete; they are fetched again.
    op.execute(
        "DELETE FROM source_stock_tiles t WHERE t.payload IS NOT NULL AND t.feature_count > 0 "
        "AND NOT EXISTS (SELECT 1 FROM source_stock_features f WHERE f.tile_id = t.id)"
    )
    op.drop_column("source_stock_tiles", "payload")
