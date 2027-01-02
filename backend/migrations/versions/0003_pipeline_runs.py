"""Track execution attempts and their per-record failures."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_pipeline_runs"
down_revision = "0002_financial_etl_foundation"
branch_labels = None
depends_on = None

RUN_STATE = """
(
    status = 'RUNNING' AND finished_at IS NULL AND error_code IS NULL AND error_stage IS NULL
    AND received_count IS NULL AND inserted_count IS NULL
    AND duplicate_count IS NULL AND rejected_count IS NULL
) OR (
    finished_at IS NOT NULL AND finished_at >= started_at AND (
        (status = 'FAILED' AND error_stage IS NOT NULL AND error_code IS NOT NULL
         AND received_count IS NULL AND inserted_count IS NULL
         AND duplicate_count IS NULL AND rejected_count IS NULL)
        OR
        (received_count IS NOT NULL AND inserted_count IS NOT NULL
         AND duplicate_count IS NOT NULL AND rejected_count IS NOT NULL
         AND inserted_count >= 0 AND duplicate_count >= 0 AND rejected_count >= 0
         AND received_count = inserted_count + duplicate_count + rejected_count
         AND error_stage IS NULL AND error_code IS NULL AND (
             (status = 'SUCCEEDED' AND rejected_count = 0)
             OR (status = 'PARTIAL_SUCCESS' AND rejected_count BETWEEN 1 AND received_count - 1)
             OR (status = 'FAILED' AND rejected_count > 0 AND rejected_count = received_count)
         ))
    )
)
"""


def upgrade() -> None:
    op.create_table(
        "pipeline_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("data_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "source_type",
            sa.Enum(
                "CSV",
                "EXCEL",
                "JSON",
                "XML",
                "REST_API",
                native_enum=False,
                create_constraint=True,
                name="ck_pipeline_runs_source_type",
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "RUNNING",
                "SUCCEEDED",
                "PARTIAL_SUCCESS",
                "FAILED",
                native_enum=False,
                create_constraint=True,
                name="ck_pipeline_runs_status",
            ),
            nullable=False,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("received_count", sa.Integer()),
        sa.Column("inserted_count", sa.Integer()),
        sa.Column("duplicate_count", sa.Integer()),
        sa.Column("rejected_count", sa.Integer()),
        sa.Column("error_stage", sa.String(32)),
        sa.Column("error_code", sa.String(80)),
        sa.CheckConstraint(RUN_STATE, name="ck_pipeline_runs_state"),
    )
    op.create_index("ix_pipeline_runs_source_started", "pipeline_runs", ["source_id", "started_at"])
    op.create_table(
        "failed_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("pipeline_runs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("record_index", sa.Integer(), nullable=False),
        sa.Column("row_number", sa.Integer()),
        sa.Column("worksheet", sa.String()),
        sa.Column("issues", postgresql.JSONB(), nullable=False),
        sa.Column("raw_payload", postgresql.JSONB(none_as_null=True)),
        sa.UniqueConstraint("run_id", "record_index", name="uq_failed_records_run_index"),
        sa.CheckConstraint(
            "record_index > 0 AND (row_number IS NULL OR row_number > 0)",
            name="ck_failed_records_position",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(issues) = 'array' AND jsonb_array_length(issues) > 0",
            name="ck_failed_records_issues",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(raw_payload) = 'object'", name="ck_failed_records_payload"
        ),
    )


def downgrade() -> None:
    op.drop_table("failed_records")
    op.drop_table("pipeline_runs")
