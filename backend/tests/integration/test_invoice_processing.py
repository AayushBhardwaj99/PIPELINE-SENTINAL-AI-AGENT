"""Exercise actual commits, transaction rollback and competing PostgreSQL writers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.models import DataSource, Invoice, SchemaMapping, SourceType, Transformation
from app.pipelines.extraction import APIEndpoint, ExtractedRecord, ExtractionResult, get_extractor
from app.pipelines.processing import (
    BatchError,
    ConfigurationError,
    Status,
    process_batch,
)
from app.pipelines.processing.loading import CHUNK_SIZE

pytestmark = pytest.mark.integration
SAMPLES = Path(__file__).resolve().parents[2] / "scripts/samples"


@pytest.fixture
def sessions(engine):
    return sessionmaker(engine)


def register(sessions, kind=SourceType.CSV, *, active=True, extra=None):
    with sessions.begin() as session:
        source = DataSource(name=f"Synthetic {uuid4().hex}", source_type=kind, is_active=active)
        source.schema_mappings = [
            SchemaMapping(source_field="bill_no", target_field="invoice_number", is_required=True),
            SchemaMapping(
                source_field="supplier",
                target_field="vendor_name",
                transformation=Transformation.TRIM,
            ),
            SchemaMapping(source_field="issued_on", target_field="invoice_date"),
            SchemaMapping(source_field="amt", target_field="amount"),
            SchemaMapping(
                source_field="money",
                target_field="currency",
                transformation=Transformation.UPPER,
                default_value="inr",
            ),
            SchemaMapping(source_field="due", target_field="due_date"),
        ]
        if extra is not None:
            source.schema_mappings.append(extra)
        session.add(source)
        session.flush()
        return source.id


def bill(number="001", amount="1.10", **other):
    return {
        "bill_no": number,
        "amt": amount,
        "supplier": " Synthetic ",
        "issued_on": "2026-02-01",
        **other,
    }


def extracted(*rows):
    return ExtractionResult(
        SourceType.CSV,
        "synthetic",
        tuple(ExtractedRecord(i, row, i + 1) for i, row in enumerate(rows, 1)),
        0,
        {},
    )


def stored(sessions):
    with sessions() as session:
        return session.scalars(select(Invoice).order_by(Invoice.invoice_number)).all()


def test_non_contract_values_do_not_abort_valid_rows(sessions):
    source_id = register(sessions)
    malformed = bill("bad", notes={"details": ["contains\0nul"]})
    result = process_batch(source_id, extracted(bill(amount=0.1), malformed, bill()), sessions)
    assert counts(result) == (1, 0, 2)
    assert [row.errors[0].code for row in result.outcomes[:2]] == ["invalid_raw_payload"] * 2
    assert result.outcomes[0].row_number == 2
    assert result.outcomes[1].raw_payload == malformed
    assert len(stored(sessions)) == 1


def test_commit_failure_never_returns_provisional_counts(sessions):
    source_id = register(sessions)

    @event.listens_for(sessions, "before_commit", once=True)
    def interrupt_commit(session):
        assert session.scalar(select(Invoice.invoice_number)) == "001"
        raise OperationalError(None, None, RuntimeError("private-marker"))

    with pytest.raises(BatchError) as caught:
        process_batch(source_id, extracted(bill()), sessions)
    assert caught.value.code == "database_failure"
    assert "private-marker" not in str(caught.value)
    assert not stored(sessions)


def counts(result):
    totals = result.inserted_count, result.duplicate_count, result.rejected_count
    assert sum(totals) == result.received_count == len(result.outcomes)
    assert result.duration_ms >= 0
    assert all(bool(o.errors) == (o.status == Status.REJECTED) for o in result.outcomes)
    return totals


def test_mixed_outcomes_raw_snapshot_and_replay(sessions):
    source_id = register(sessions)
    first = bill(amount="1.100", nested={"notes": ["private-synthetic", None, True]})
    invalid = bill("invalid", "-100", nested={"notes": ["private-synthetic"]})
    batch = extracted(
        first,
        bill(supplier="Synthetic"),
        bill(amount="2", number="002"),
        bill(amount="3", number="002"),
        invalid,
    )
    result = process_batch(source_id, batch, sessions)
    assert counts(result) == (1, 1, 3)
    assert [o.record_index for o in result.outcomes] == [1, 2, 3, 4, 5]
    assert result.outcomes[-1].row_number == 6
    assert [o.errors[0].code for o in result.outcomes[2:]] == [
        "conflicting_duplicate",
        "conflicting_duplicate",
        "invalid_amount",
    ]
    assert "private-synthetic" not in result.model_dump_json() + repr(result)
    assert "raw_payload" not in result.model_dump_json()
    assert result.outcomes[-1].raw_payload == invalid
    assert first["supplier"] == " Synthetic "
    assert counts(process_batch(source_id, batch, sessions)) == (0, 2, 3)
    first["nested"]["notes"].clear()
    invalid["nested"]["notes"].clear()
    assert result.outcomes[-1].raw_payload["nested"]["notes"] == ["private-synthetic"]
    (invoice,) = stored(sessions)
    assert invoice.source_id == source_id and invoice.vendor_name == "Synthetic"
    assert invoice.raw_payload == result.outcomes[0].raw_payload
    assert invoice.raw_payload["nested"]["notes"] == ["private-synthetic", None, True]
    assert invoice.amount == Decimal("1.10") and invoice.raw_payload["amt"] == "1.100"


def test_empty_all_invalid_and_all_conflicting(sessions):
    source_id = register(sessions)
    assert counts(process_batch(source_id, extracted(), sessions)) == (0, 0, 0)
    assert counts(process_batch(source_id, extracted({}, bill(amount=False)), sessions)) == (
        0,
        0,
        2,
    )
    result = process_batch(source_id, extracted(bill(), bill(amount="0"), bill()), sessions)
    assert counts(result) == (0, 0, 3)
    assert all(o.errors[0].code == "conflicting_duplicate" for o in result.outcomes)
    assert not stored(sessions)


def test_authoritative_existing_row_and_cross_source_identity(sessions):
    first, second = register(sessions), register(sessions)
    process_batch(first, extracted(bill()), sessions)
    (original,) = stored(sessions)
    result = process_batch(
        first,
        extracted(
            bill(money="usd"),
            bill(amount="1.1"),
            bill(due="2026-02-01"),
            bill(supplier="Other"),
            bill(issued_on="2026-02-02"),
            bill(amount="1.11"),
        ),
        sessions,
    )
    assert counts(result) == (0, 1, 5)
    assert result.outcomes[1].status == Status.SKIPPED_DUPLICATE
    (actual,) = stored(sessions)
    assert (actual.id, actual.updated_at, actual.raw_payload) == (
        original.id,
        original.updated_at,
        original.raw_payload,
    )
    assert counts(process_batch(second, extracted(bill(amount="9.99")), sessions)) == (1, 0, 0)
    assert {row.source_id for row in stored(sessions)} == {first, second}


def test_configuration_failures_precede_writes(sessions):
    for source_id, code in [
        (uuid4(), "unknown_source"),
        (register(sessions, active=False), "inactive_source"),
        (register(sessions, SourceType.XML), "source_type_mismatch"),
        (
            register(sessions, extra=SchemaMapping(source_field="other", target_field="amount")),
            "ambiguous_mapping",
        ),
        (
            register(sessions, extra=SchemaMapping(source_field="other", target_field="tax")),
            "unsupported_target",
        ),
    ]:
        with pytest.raises(ConfigurationError) as error:
            process_batch(source_id, extracted(bill()), sessions)
        assert error.value.code == code
    assert not stored(sessions)


def test_five_real_extractors_share_business_values(sessions):
    datasets = [
        get_extractor(kind).extract(SAMPLES / f"invoices.{ext}")
        for kind, ext in (("CSV", "csv"), ("EXCEL", "xlsx"), ("JSON", "json"), ("XML", "xml"))
    ]
    api = get_extractor(
        "REST_API",
        endpoints={
            "billing": APIEndpoint(url="https://billing.test", records_path="data.invoices")
        },
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=(SAMPLES / "api_response.json").read_bytes())
        ),
    )
    datasets.append(api.extract("billing"))
    for batch in datasets:
        source_id = register(sessions, batch.source_type)
        result = process_batch(source_id, batch, sessions)
        assert counts(result) == (2, 0, 0)
        assert counts(process_batch(source_id, batch, sessions)) == (0, 2, 0)
        assert result.outcomes[0].row_number == batch.records[0].row_number
        assert result.outcomes[0].worksheet == batch.records[0].worksheet
    rows = stored(sessions)
    assert len(rows) == 10
    assert {
        (r.invoice_number, r.vendor_name, r.invoice_date, r.due_date, r.amount, r.currency)
        for r in rows
    } == {
        ("000123", "Fablefinch, Ltd", date(2026, 1, 15), None, Decimal("25000.50"), "INR"),
        ("000124", "Étoile Paperworks", date(2026, 1, 16), None, Decimal("4.05"), "INR"),
    }


def test_bounded_queries_across_chunks(engine, sessions):
    source_id = register(sessions)
    statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def count_queries(conn, cursor, statement, params, context, many):
        statements.append(statement)

    batch = extracted(*(bill(f"{i:04}") for i in range(CHUNK_SIZE + 1)))
    assert counts(process_batch(source_id, batch, sessions)) == (CHUNK_SIZE + 1, 0, 0)
    assert sum("FROM schema_mappings" in s for s in statements) == 1
    assert sum("FROM invoices" in s for s in statements) == 2
    assert sum("INSERT INTO invoices" in s for s in statements) == 2


def test_unrelated_integrity_error_rolls_back_first_chunk(engine, sessions):
    source_id = register(sessions)
    # A real foreign-key failure during the second INSERT cannot be a duplicate.
    inserts = 0

    @event.listens_for(engine, "before_cursor_execute")
    def fail_second(conn, cursor, statement, params, context, many):
        nonlocal inserts
        if statement.startswith("INSERT INTO invoices"):
            inserts += 1
            if inserts == 2:
                cursor.execute(
                    "INSERT INTO schema_mappings (id,source_id,source_field,target_field) "
                    "VALUES (%s,%s,%s,%s)",
                    (uuid4(), uuid4(), "private-marker", "amount"),
                )

    batch = extracted(*(bill(f"{i:04}") for i in range(CHUNK_SIZE + 1)))
    with pytest.raises(BatchError) as error:
        process_batch(source_id, batch, sessions)
    assert inserts == 2 and error.value.code == "database_failure"
    assert "private-marker" not in str(error.value)
    assert not hasattr(error.value, "inserted_count")
    assert not stored(sessions)


@pytest.mark.parametrize("other", ["1.100", "3.99"])
def test_concurrent_inserts_compare_actual_winner(sessions, engine, other):
    source_id = register(sessions)
    ready = Barrier(2, timeout=10)

    @event.listens_for(engine, "before_cursor_execute")
    def coordinate(conn, cursor, statement, params, context, many):
        if statement.startswith("INSERT INTO invoices"):
            ready.wait()

    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [
            pool.submit(process_batch, source_id, extracted(bill(amount=value)), sessions)
            for value in ("1.10", other)
        ]
        results = [task.result(timeout=20) for task in tasks]
    assert sorted(counts(result) for result in results) == [
        (0, 1, 0) if other == "1.100" else (0, 0, 1),
        (1, 0, 0),
    ]
    (invoice,) = stored(sessions)
    winner = next(result for result in results if result.inserted_count)
    assert invoice.raw_payload == winner.outcomes[0].raw_payload
    assert invoice.amount == Decimal(invoice.raw_payload["amt"])
