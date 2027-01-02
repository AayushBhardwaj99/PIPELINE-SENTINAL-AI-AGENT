"""Synchronous, tracked execution of one trusted input for a registered source."""

from collections import Counter
from datetime import datetime
from itertools import batched
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.models import DataSource, FailedRecord, PipelineRun, RunStatus, SourceType
from app.pipelines.extraction import ExtractionError, get_extractor
from app.pipelines.processing import BatchError, ConfigurationError, DateFormat, Status
from app.pipelines.processing.models import Outcome
from app.pipelines.processing.service import stage_batch


class RunSummary(BaseModel, frozen=True, from_attributes=True):
    id: UUID
    source_id: UUID
    source_type: SourceType
    status: RunStatus
    started_at: datetime
    finished_at: datetime
    received_count: int | None
    inserted_count: int | None
    duplicate_count: int | None
    rejected_count: int | None
    error_stage: str | None
    error_code: str | None

    @property
    def duration_ms(self) -> float:
        return (self.finished_at - self.started_at).total_seconds() * 1000


class TrackingError(Exception):
    """The caller must reconcile this ID before assuming a terminal state."""

    def __init__(self, run_id: UUID):
        super().__init__("Could not confirm pipeline run state")
        self.run_id = run_id


def _start(
    sessions: sessionmaker[Session], run_id: UUID, source_id: UUID
) -> tuple[SourceType, bool]:
    with sessions.begin() as session:
        source = session.get(DataSource, source_id)
        if source is None:
            raise ConfigurationError("unknown_source", "Source does not exist")
        session.add(PipelineRun(id=run_id, source_id=source_id, source_type=source.source_type))
        return source.source_type, source.is_active


def _finish(session: Session, run: PipelineRun) -> RunSummary:
    run.finished_at = func.clock_timestamp()
    session.flush()
    return RunSummary.model_validate(run)


def _abort(sessions: sessionmaker[Session], run_id: UUID, stage: str, code: str) -> RunSummary:
    # The previous transaction has closed. Re-read under lock in case COMMIT
    # succeeded but the connection was lost before acknowledgement.
    try:
        with sessions.begin() as session:
            run = session.get(PipelineRun, run_id, with_for_update=True)
            if run is None:
                raise TrackingError(run_id)
            if run.status != RunStatus.RUNNING:
                return RunSummary.model_validate(run)
            run.status = RunStatus.FAILED
            run.error_stage = stage
            run.error_code = code
            return _finish(session, run)
    except (SQLAlchemyError, ValidationError):
        raise TrackingError(run_id) from None


def _failure(run_id: UUID, row: Outcome, retain: bool) -> dict[str, object]:
    # Invalid raw payloads may be impossible to represent in PostgreSQL JSONB.
    safe_to_store = all(issue.code != "invalid_raw_payload" for issue in row.errors)
    return {
        "run_id": run_id,
        "record_index": row.record_index,
        "row_number": row.row_number,
        "worksheet": row.worksheet,
        "issues": [issue.model_dump() for issue in row.errors],
        "raw_payload": row.raw_payload if retain and safe_to_store else None,
    }


def _complete(
    session: Session, run: PipelineRun, outcomes: tuple[Outcome, ...], retain_failed_payloads: bool
) -> RunSummary:
    # Executing SQL can flush pending ORM changes. Keep the run in RUNNING
    # until the final timestamp, status and counts can be flushed together.
    rejected = (
        _failure(run.id, row, retain_failed_payloads)
        for row in outcomes
        if row.status == Status.REJECTED
    )
    for chunk in batched(rejected, 250):
        session.execute(insert(FailedRecord.__table__), list(chunk))

    counts = Counter(row.status for row in outcomes)
    run.received_count = len(outcomes)
    run.inserted_count = counts[Status.INSERTED]
    run.duplicate_count = counts[Status.SKIPPED_DUPLICATE]
    run.rejected_count = counts[Status.REJECTED]
    if not run.rejected_count:
        run.status = RunStatus.SUCCEEDED
    elif run.rejected_count == run.received_count:
        run.status = RunStatus.FAILED
    else:
        run.status = RunStatus.PARTIAL_SUCCESS

    return _finish(session, run)


def execute_pipeline(
    source_id: UUID,
    source: str | Path,
    session_factory: sessionmaker[Session],
    *,
    extractor_options: dict[str, object] | None = None,
    date_format: DateFormat = DateFormat.ISO,
    retain_failed_payloads: bool = False,
    expected_type: SourceType | None = None,
) -> RunSummary:
    """Run one file or configured endpoint alias. Inspect the returned terminal status."""
    run_id = uuid4()
    try:
        source_type, active = _start(session_factory, run_id, source_id)
    except SQLAlchemyError:
        raise TrackingError(run_id) from None

    stage = "configuration"
    try:
        if not active:
            raise ConfigurationError("inactive_source", "Source is inactive")
        # A registration change during upload must never turn an alias into a file path.
        if expected_type is not None and source_type != expected_type:
            raise ConfigurationError("source_type_mismatch", "Source type changed")
        if type(retain_failed_payloads) is not bool or not isinstance(date_format, DateFormat):
            raise ConfigurationError("invalid_options", "Invalid processing options")
        try:
            reader = get_extractor(source_type, **(extractor_options or {}))
        except (TypeError, ValueError):
            raise ConfigurationError("invalid_options", "Invalid extractor options") from None

        # Never keep a transaction open during file or network I/O.
        stage = "extraction"
        batch = reader.extract(source)
        stage = "processing"
        with session_factory.begin() as session:
            run = session.get(PipelineRun, run_id, with_for_update=True)
            if run is None or run.status != RunStatus.RUNNING:
                raise TrackingError(run_id)
            outcomes = stage_batch(session, source_id, batch, date_format)
            stage = "tracking"
            summary = _complete(session, run, outcomes, retain_failed_payloads)
        return summary
    except TrackingError:
        raise
    except ConfigurationError as exc:
        return _abort(session_factory, run_id, "configuration", exc.code)
    except (ExtractionError, BatchError) as exc:
        return _abort(session_factory, run_id, stage, exc.code)
    except SQLAlchemyError:
        return _abort(session_factory, run_id, stage, "database_failure")
    except ValidationError:
        return _abort(session_factory, run_id, stage, "invalid_batch_data")
    except Exception:
        # Third-party exception strings can include paths, query values or data.
        return _abort(session_factory, run_id, stage, "unexpected_failure")
