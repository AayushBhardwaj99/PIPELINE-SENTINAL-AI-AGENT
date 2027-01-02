"""A durable attempt and its rejected record evidence."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.data_source import SourceType


class RunStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    FAILED = "FAILED"


# A completed all-rejected batch has exact counts. An aborted attempt has none.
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


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    __table_args__ = (
        Index("ix_pipeline_runs_source_started", "source_id", "started_at"),
        CheckConstraint(RUN_STATE, name="ck_pipeline_runs_state"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("data_sources.id", ondelete="RESTRICT"))
    source_type: Mapped[SourceType] = mapped_column(
        Enum(
            SourceType,
            native_enum=False,
            create_constraint=True,
            name="ck_pipeline_runs_source_type",
        )
    )
    status: Mapped[RunStatus] = mapped_column(
        Enum(RunStatus, native_enum=False, create_constraint=True, name="ck_pipeline_runs_status"),
        default=RunStatus.RUNNING,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_count: Mapped[int | None]
    inserted_count: Mapped[int | None]
    duplicate_count: Mapped[int | None]
    rejected_count: Mapped[int | None]
    error_stage: Mapped[str | None] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(String(80))


class FailedRecord(Base):
    __tablename__ = "failed_records"
    __table_args__ = (
        UniqueConstraint("run_id", "record_index", name="uq_failed_records_run_index"),
        CheckConstraint(
            "record_index > 0 AND (row_number IS NULL OR row_number > 0)",
            name="ck_failed_records_position",
        ),
        CheckConstraint(
            "jsonb_typeof(issues) = 'array' AND jsonb_array_length(issues) > 0",
            name="ck_failed_records_issues",
        ),
        CheckConstraint("jsonb_typeof(raw_payload) = 'object'", name="ck_failed_records_payload"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("pipeline_runs.id", ondelete="RESTRICT"))
    record_index: Mapped[int]
    row_number: Mapped[int | None]
    worksheet: Mapped[str | None] = mapped_column(String)
    issues: Mapped[list[dict[str, object]]] = mapped_column(JSONB)
    raw_payload: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))
