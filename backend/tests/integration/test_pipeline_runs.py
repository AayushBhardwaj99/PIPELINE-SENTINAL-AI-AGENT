"""Exercise run lifecycles on real, disposable PostgreSQL databases."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from alembic import command
from sqlalchemy import event, func, inspect, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker

from app.models import (
    DataSource,
    FailedRecord,
    Invoice,
    PipelineRun,
    RunStatus,
    SchemaMapping,
    SourceType,
)
from app.pipelines.extraction import APIEndpoint, get_extractor
from app.pipelines.processing import ConfigurationError, DateFormat, process_batch
from app.pipelines.runner import TrackingError, execute_pipeline

pytestmark = pytest.mark.integration
SAMPLES = Path(__file__).resolve().parents[2] / "scripts/samples"


@pytest.fixture
def sessions(engine):
    return sessionmaker(engine)


def register(sessions, kind=SourceType.CSV, *, active=True, mapped=True):
    with sessions.begin() as session:
        source = DataSource(name=str(uuid4()), source_type=kind, is_active=active)
        if mapped:
            source.schema_mappings = [
                SchemaMapping(source_field=key, target_field=target, transformation=rule)
                for key, target, rule in [
                    ("bill_no", "invoice_number", None),
                    ("supplier", "vendor_name", "TRIM"),
                    ("amt", "amount", None),
                    ("issued_on", "invoice_date", None),
                ]
            ]
        session.add(source)
        session.flush()
        return source.id


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_partial_replay_keeps_separate_evidence_and_hides_raw_by_default(sessions):
    source_id = register(sessions)
    first = execute_pipeline(source_id, SAMPLES / "processing.csv", sessions)
    replay = execute_pipeline(
        source_id, SAMPLES / "processing.csv", sessions, retain_failed_payloads=True
    )
    assert first.id != replay.id
    assert (first.inserted_count, first.duplicate_count) == (1, 1)
    assert (replay.inserted_count, replay.duplicate_count) == (0, 2)
    with sessions() as session:
        assert count(session, Invoice) == 1
        assert count(session, PipelineRun) == 2
        for result in (first, replay):
            assert result.status == RunStatus.PARTIAL_SUCCESS
            assert result.received_count == 6 and result.rejected_count == 4
            assert result.duration_ms >= 0 and result.started_at.tzinfo
            assert "Fablefinch" not in result.model_dump_json()
            assert session.get(PipelineRun, result.id).status == result.status
            rows = session.scalars(
                select(FailedRecord)
                .where(FailedRecord.run_id == result.id)
                .order_by(FailedRecord.record_index)
            ).all()
            assert [r.record_index for r in rows] == [3, 4, 5, 6]
            assert [r.row_number for r in rows] == [4, 5, 6, 7]
            assert [r.issues[0]["code"] for r in rows] == [
                "conflicting_duplicate",
                "conflicting_duplicate",
                "invalid_amount",
                "invalid_invoice_date",
            ]
            if result == first:
                assert all(r.raw_payload is None for r in rows)
            else:
                assert rows[2].raw_payload["amt"] == "-1.00"


@pytest.mark.parametrize(
    ("kind", "ext"),
    [
        (SourceType.CSV, "csv"),
        (SourceType.EXCEL, "xlsx"),
        (SourceType.JSON, "json"),
        (SourceType.XML, "xml"),
    ],
)
def test_clean_file_and_duplicate_only_replay(sessions, kind, ext):
    key = register(sessions, kind)
    for inserted in [2, 0]:
        run = execute_pipeline(key, SAMPLES / f"invoices.{ext}", sessions)
        assert run.status == RunStatus.SUCCEEDED and run.source_type == kind
        assert run.received_count == 2 and run.inserted_count == inserted
        assert run.duplicate_count == 2 - inserted and run.rejected_count == 0
        assert run.error_code is None
    with sessions() as session:
        assert count(session, FailedRecord) == 0


@pytest.mark.parametrize("status", [200, 401])
def test_running_visible_before_mock_http_and_no_transport_secrets(sessions, status):
    key = register(sessions, SourceType.REST_API)
    seen = []

    def handler(request):
        with sessions() as observer:
            run = observer.scalars(select(PipelineRun)).one()
            assert run.status == RunStatus.RUNNING and run.finished_at is None
            assert run.received_count is None
            seen.append(run.id)
        return httpx.Response(status, content=(SAMPLES / "api_response.json").read_bytes())

    options = {
        "endpoints": {
            "billing": APIEndpoint(
                url="https://billing.test/private",
                records_path="data.invoices",
                authorization="Bearer demo-marker",
            )
        },
        "transport": httpx.MockTransport(handler),
    }
    result = execute_pipeline(key, "billing", sessions, extractor_options=options)
    assert seen == [result.id]
    assert "demo-marker" not in result.model_dump_json()
    assert "billing.test" not in result.model_dump_json()
    if status == 200:
        assert result.inserted_count == 2
    else:
        assert result.error_stage == "extraction"
        assert result.error_code == "external_api_authentication"
        assert result.status == RunStatus.FAILED and result.inserted_count is None


def test_empty_and_all_rejected_are_accounted(sessions):
    key = register(sessions)
    empty = execute_pipeline(key, SAMPLES / "empty.csv", sessions)
    assert empty.status == RunStatus.SUCCEEDED and empty.received_count == 0
    invalid = execute_pipeline(key, SAMPLES / "business_invalid.csv", sessions)
    assert invalid.status == RunStatus.FAILED and invalid.error_code is None
    assert invalid.received_count == invalid.rejected_count == 1
    assert invalid.inserted_count == invalid.duplicate_count == 0
    with sessions() as session:
        row = session.scalars(select(FailedRecord)).one()
        assert {i["code"] for i in row.issues} == {"invalid_invoice_date", "invalid_amount"}
        assert all(i["stage"] == "validation" and i["source_field"] for i in row.issues)


def test_preflight_and_extraction_errors_have_no_fabricated_counts(sessions):
    with pytest.raises(ConfigurationError, match="does not exist"):
        execute_pipeline(uuid4(), SAMPLES / "invoices.csv", sessions)
    good = register(sessions)
    for key, name, stage, code in [
        (register(sessions, active=False), "absent.csv", "configuration", "inactive_source"),
        (register(sessions, mapped=False), "invoices.csv", "configuration", "missing_mapping"),
        (good, "missing_columns.csv", "extraction", "invalid_source_structure"),
        (good, "private-marker.csv", "extraction", "source_read_error"),
    ]:
        run = execute_pipeline(key, SAMPLES / name, sessions)
        assert run.status == RunStatus.FAILED
        assert (run.error_stage, run.error_code) == (stage, code)
        assert run.received_count is None and run.rejected_count is None
        assert "private-marker" not in run.model_dump_json()
    with sessions() as session:
        assert count(session, PipelineRun) == 4
        assert count(session, Invoice) == count(session, FailedRecord) == 0


def test_options_and_worksheet_coordinates(sessions, tmp_path):
    csv = tmp_path / "synthetic.csv"
    csv.write_text("bill_no;supplier;amt;issued_on\n0001;Example;1.00;31/12/2026")
    result = execute_pipeline(
        register(sessions),
        csv,
        sessions,
        extractor_options={"delimiter": ";"},
        date_format=DateFormat.DAY_SLASH,
    )
    assert result.inserted_count == 1
    result = execute_pipeline(
        register(sessions, SourceType.EXCEL),
        SAMPLES / "invoices.xlsx",
        sessions,
        date_format=DateFormat.DAY_SLASH,
    )
    assert result.rejected_count == 2
    with sessions() as session:
        assert sorted(
            (r.worksheet, r.row_number) for r in session.scalars(select(FailedRecord))
        ) == [("Invoices", 2), ("Invoices", 3)]


def test_evidence_failure_rolls_back_invoices_and_prior_evidence(sessions, engine, tmp_path):
    key = register(sessions)
    path = tmp_path / "chunked.csv"
    path.write_text(
        "bill_no,supplier,amt,issued_on\n1,Example,1,2026-01-01\n"
        + "2,Example,-1,2026-01-01\n" * 251
    )
    writes = []

    @event.listens_for(engine, "before_cursor_execute")
    def fail_second(conn, cursor, statement, params, context, many):
        if statement.startswith("INSERT INTO failed_records"):
            writes.append(1)
            if len(writes) == 2:
                raise OperationalError(None, None, RuntimeError("private detail"))

    result = execute_pipeline(key, path, sessions)
    assert len(writes) == 2
    assert result.status == RunStatus.FAILED and result.inserted_count is None
    assert result.error_stage == "tracking" and result.error_code == "database_failure"
    assert "private detail" not in result.model_dump_json()
    with sessions() as session:
        assert count(session, Invoice) == count(session, FailedRecord) == 0
        assert session.get(PipelineRun, result.id).status == RunStatus.FAILED


@pytest.mark.parametrize("hook", ["before_commit", "after_commit"])
def test_commit_interruption_reconciles_durable_state(sessions, hook):
    key = register(sessions)
    commits = []

    @event.listens_for(sessions, hook)
    def interrupt(session):
        commits.append(1)
        if len(commits) == 2:
            raise OperationalError(None, None, RuntimeError("private detail"))

    result = execute_pipeline(key, SAMPLES / "processing.csv", sessions)
    with sessions() as session:
        if hook == "before_commit":
            assert result.status == RunStatus.FAILED and result.inserted_count is None
            assert count(session, Invoice) == count(session, FailedRecord) == 0
        else:
            assert result.status == RunStatus.PARTIAL_SUCCESS and result.inserted_count == 1
            assert count(session, Invoice) == 1 and count(session, FailedRecord) == 4


def test_tracking_outage_signals_unconfirmed_state(sessions):
    key = register(sessions)

    @event.listens_for(sessions, "before_commit")
    def stop(session):
        raise OperationalError(None, None, RuntimeError("private detail"))

    with pytest.raises(TrackingError) as failure:
        execute_pipeline(key, SAMPLES / "invoices.csv", sessions)
    assert failure.value.run_id and "private" not in str(failure.value)
    with sessions() as session:
        assert count(session, PipelineRun) == count(session, Invoice) == 0


def test_parallel_runs_keep_distinct_ids_and_consistent_totals(sessions, engine):
    key = register(sessions)
    ready = Barrier(2, timeout=10)

    @event.listens_for(engine, "before_cursor_execute")
    def overlap(conn, cursor, statement, params, context, many):
        if statement.startswith("INSERT INTO invoices"):
            ready.wait()

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [
            pool.submit(execute_pipeline, key, SAMPLES / "processing.csv", sessions)
            for _ in range(2)
        ]
        runs = [task.result(timeout=20) for task in pending]

    assert runs[0].id != runs[1].id
    assert sorted(r.inserted_count for r in runs) == [0, 1]
    assert sorted(r.duplicate_count for r in runs) == [1, 2]
    with sessions() as session:
        assert count(session, Invoice) == 1
        for run in runs:
            assert run.status == RunStatus.PARTIAL_SUCCESS
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(FailedRecord)
                    .where(FailedRecord.run_id == run.id)
                )
                == 4
            )


def test_unknown_reader_options_do_not_leak_input(sessions):
    result = execute_pipeline(
        register(sessions),
        SAMPLES / "processing.csv",
        sessions,
        extractor_options={"unexpected": "private-marker"},
    )
    assert result.error_stage == "configuration" and result.error_code == "invalid_options"
    assert "private-marker" not in result.model_dump_json()


def test_unexpected_extractor_exception_is_sanitized(sessions, monkeypatch):
    def crash(*args, **kwargs):
        raise RuntimeError("private-marker")

    monkeypatch.setattr("app.pipelines.extraction.csv_extractor.CSVExtractor.extract", crash)
    result = execute_pipeline(register(sessions), SAMPLES / "processing.csv", sessions)
    assert result.status == RunStatus.FAILED
    assert result.error_code == "unexpected_failure" and result.error_stage == "extraction"
    with sessions() as session:
        stored = session.get(PipelineRun, result.id)
        assert "private-marker" not in str(vars(stored))
        assert count(session, Invoice) == 0


def test_database_guards_run_state_and_unique_positions(sessions):
    key = register(sessions)
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.add(
            PipelineRun(
                source_id=key,
                source_type=SourceType.CSV,
                status=RunStatus.SUCCEEDED,
                inserted_count=1,
            )
        )
    run = execute_pipeline(key, SAMPLES / "business_invalid.csv", sessions)
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.add(FailedRecord(run_id=run.id, record_index=1, issues=[{"code": "repeat"}]))
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.delete(session.get(PipelineRun, run.id))
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.delete(session.get(DataSource, key))


def test_downgrade_preserves_source_mappings_and_invoices(sessions, engine, migrations):
    key = register(sessions)
    execute_pipeline(key, SAMPLES / "processing.csv", sessions)
    command.downgrade(migrations, "0002_financial_etl_foundation")
    assert not inspect(engine).has_table("pipeline_runs")
    assert not inspect(engine).has_table("failed_records")
    with sessions() as session:
        assert session.get(DataSource, key)
        assert count(session, SchemaMapping) == 4
        original = session.scalar(select(Invoice.id))
        assert original
    assert (
        process_batch(
            key, get_extractor("CSV").extract(SAMPLES / "processing.csv"), sessions
        ).inserted_count
        == 0
    )
    command.upgrade(migrations, "head")
    command.check(migrations)
    with sessions() as session:
        assert session.scalar(select(Invoice.id)) == original
        assert count(session, PipelineRun) == 0
