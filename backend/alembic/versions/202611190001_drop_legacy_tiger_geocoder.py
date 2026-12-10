"""Drop the unused legacy PostGIS TIGER geocoder extension.

Databases initialised from the former ``postgis/postgis`` base image carry
``postgis_tiger_geocoder`` (US Census address geocoding). GeoIntel never used
it, and the PostGIS 3.7 packages in the current image no longer ship it. A
database dump that still contains the extension therefore cannot be restored
on the current image, which breaks isolated restore proofs and rollback.

The extension is dropped without CASCADE: if anything outside the extension
depends on it, the migration fails instead of silently removing data. The
``tiger`` and ``tiger_data`` schemas created next to it are removed only when
they are empty. ``fuzzystrmatch`` is left in place; it is a standard contrib
extension that the current image still provides.

The downgrade is a no-op: the current image cannot recreate the extension, and
nothing in GeoIntel needs it.
"""

from alembic import op

revision = "202611190001"
down_revision = "202608230001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS postgis_tiger_geocoder")
    for schema in ("tiger_data", "tiger"):
        op.execute(
            f"""
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = '{schema}') THEN
                BEGIN
                  EXECUTE 'DROP SCHEMA {schema} RESTRICT';
                EXCEPTION WHEN dependent_objects_still_exist THEN
                  RAISE NOTICE 'Schema {schema} is not empty and is kept.';
                END;
              END IF;
            END
            $$;
            """
        )


def downgrade() -> None:
    pass
