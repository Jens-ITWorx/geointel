"""Include the official and canonical repaired MSP 2026 geometry types."""

from alembic import op

revision = "202612020001"
down_revision = "202611190001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Follow the existing model source correction. PostgreSQL holds the
    # table lock and restores the guard on transaction rollback.
    op.execute("ALTER TABLE source_registry DISABLE TRIGGER trg_source_registry_write_guard")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM source_registry
                WHERE source_key = 'rbins_msp_2026'
                  AND (
                    classification IS DISTINCT FROM 'authoritative'
                    OR registry_metadata_json ->> 'registry_owner' IS DISTINCT FROM 'server'
                    OR expected_geometry_types_json::jsonb IS NULL
                    OR expected_geometry_types_json::jsonb NOT IN (
                        '["Polygon", "MultiPolygon"]'::jsonb,
                        '["Polygon", "MultiPolygon", "Point", "MultiPoint"]'::jsonb,
                        '["Polygon", "MultiPolygon", "Point", "MultiPoint", "LineString", "GeometryCollection"]'::jsonb
                    )
                  )
            ) THEN
                RAISE EXCEPTION 'Unfamiliar immutable rbins_msp_2026 source contract';
            END IF;
            UPDATE source_registry
            SET expected_geometry_types_json =
                '["Polygon", "MultiPolygon", "Point", "MultiPoint", "LineString", "GeometryCollection"]'::json,
                updated_at = now()
            WHERE source_key = 'rbins_msp_2026'
              AND expected_geometry_types_json::jsonb IN (
                  '["Polygon", "MultiPolygon"]'::jsonb,
                  '["Polygon", "MultiPolygon", "Point", "MultiPoint"]'::jsonb
              );
        END;
        $$;
        """
    )
    op.execute("ALTER TABLE source_registry ENABLE TRIGGER trg_source_registry_write_guard")


def downgrade() -> None:
    # Retain this factual schema correction for existing validation evidence.
    pass
