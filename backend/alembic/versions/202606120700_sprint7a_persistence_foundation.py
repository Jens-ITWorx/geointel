"""Add Sprint 7A vector feature and QA persistence foundation."""

from alembic import op
import sqlalchemy as sa
from geoalchemy2 import Geometry


revision = "202606120700"
down_revision = "202606120001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vector_features",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True),
        sa.Column("dataset_id", sa.UUID(as_uuid=True), sa.ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("feature_class", sa.Text(), nullable=True),
        sa.Column("source_feature_id", sa.Text(), nullable=True),
        sa.Column("properties_json", sa.JSON(), nullable=True),
        sa.Column("geometry", Geometry("GEOMETRY", srid=4326, spatial_index=False), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
    )
    op.create_index("ix_vector_features_dataset_id", "vector_features", ["dataset_id"])
    op.create_index("ix_vector_features_geometry", "vector_features", ["geometry"], postgresql_using="gist")

    op.create_table(
        "quality_checks",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", sa.UUID(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.UUID(as_uuid=True), sa.ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("analysis_run_id", sa.UUID(as_uuid=True), sa.ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("candidate_dataset_id", sa.UUID(as_uuid=True), sa.ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reference_dataset_id", sa.UUID(as_uuid=True), sa.ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("check_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("parameters_json", sa.JSON(), nullable=True),
        sa.Column("findings_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_quality_checks_project_id", "quality_checks", ["project_id"])
    op.create_index("ix_quality_checks_reference_dataset_id", "quality_checks", ["reference_dataset_id"])
    op.create_index("ix_quality_checks_candidate_dataset_id", "quality_checks", ["candidate_dataset_id"])
    op.create_index("ix_quality_checks_analysis_run_id", "quality_checks", ["analysis_run_id"])

    op.create_table(
        "metrics",
        sa.Column("id", sa.UUID(as_uuid=True), primary_key=True),
        sa.Column("quality_check_id", sa.UUID(as_uuid=True), sa.ForeignKey("quality_checks.id", ondelete="CASCADE"), nullable=True),
        sa.Column("analysis_run_id", sa.UUID(as_uuid=True), sa.ForeignKey("analysis_runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("metric_key", sa.Text(), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=True),
        sa.Column("metric_unit", sa.Text(), nullable=True),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()")),
    )
    op.create_index("ix_metrics_quality_check_id", "metrics", ["quality_check_id"])
    op.create_index("ix_metrics_analysis_run_id", "metrics", ["analysis_run_id"])


def downgrade() -> None:
    op.drop_index("ix_metrics_analysis_run_id", table_name="metrics")
    op.drop_index("ix_metrics_quality_check_id", table_name="metrics")
    op.drop_table("metrics")
    op.drop_index("ix_quality_checks_analysis_run_id", table_name="quality_checks")
    op.drop_index("ix_quality_checks_candidate_dataset_id", table_name="quality_checks")
    op.drop_index("ix_quality_checks_reference_dataset_id", table_name="quality_checks")
    op.drop_index("ix_quality_checks_project_id", table_name="quality_checks")
    op.drop_table("quality_checks")
    op.drop_index("ix_vector_features_geometry", table_name="vector_features", postgresql_using="gist")
    op.drop_index("ix_vector_features_dataset_id", table_name="vector_features")
    op.drop_table("vector_features")
