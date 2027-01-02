"""Financial storage constraints and the Phase 1 to Phase 2 migration boundary."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.db.session import build_engine
from app.models import DataSource, Invoice, SchemaMapping, SourceType, Transformation

pytestmark = pytest.mark.integration


@pytest.fixture
def source_id(engine: Engine) -> UUID:
    with Session(engine) as session, session.begin():
        source = DataSource(name="Test", source_type=SourceType.CSV)
        session.add(source)
        session.flush()
        return source.id


def invoice_values() -> dict[str, object]:
    return {
        "invoice_number": "INV-001",
        "vendor_name": "Synthetic Vendor",
        "invoice_date": date(2026, 1, 10),
        "amount": Decimal("9999999999999999.99"),
        "raw_payload": {"Invoice No": "INV-001", "total": "9999999999999999.99"},
    }


def test_invoice_and_mapping_round_trip(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        source = DataSource(name="Example", source_type=SourceType.CSV)
        invoice = Invoice(source=source, **invoice_values())
        mapping = SchemaMapping(
            source=source,
            source_field="Invoice No",
            target_field="invoice_number",
            transformation=Transformation.TRIM,
            is_required=True,
        )
        session.add_all([invoice, mapping])
        session.flush()
        source_id = source.id

    # Reload from PostgreSQL so in-memory values cannot mask a lossy conversion.
    with Session(engine) as session, session.begin():
        source = session.get(DataSource, source_id)
        assert source is not None
        (invoice,) = source.invoices
        (mapping,) = source.schema_mappings
        for row in (invoice, mapping):
            assert isinstance(row.id, UUID)
            assert row.source is source
            assert row.created_at.utcoffset() == timedelta(0)
            assert row.updated_at == row.created_at
        assert isinstance(invoice.amount, Decimal)
        assert invoice.amount == Decimal("9999999999999999.99")
        assert invoice.currency == "INR"
        assert invoice.due_date is None
        assert invoice.raw_payload == invoice_values()["raw_payload"]
        assert mapping.transformation is Transformation.TRIM
        assert mapping.is_required is True
        assert mapping.default_value is None
        invoice.due_date = date(2026, 2, 10)
        mapping.source_field = "Invoice #"
        session.flush()
        assert invoice.updated_at > invoice.created_at
        assert mapping.updated_at > mapping.created_at


def test_invoice_numbers_and_mappings_are_scoped_to_source(engine: Engine) -> None:
    with Session(engine) as session, session.begin():
        for name in ("East", "West"):
            source = DataSource(name=name, source_type=SourceType.JSON)
            session.add(Invoice(source=source, **invoice_values()))
            mapping = SchemaMapping(
                source=source, source_field="ccy", target_field="currency", default_value="INR"
            )
            session.add(mapping)
        session.flush()
        assert mapping.is_required is False
        assert mapping.transformation is None
        source_id = source.id

    with pytest.raises(IntegrityError) as duplicate, Session(engine) as session, session.begin():
        session.add(Invoice(source_id=source_id, **invoice_values()))
    assert duplicate.value.orig.diag.constraint_name == "uq_invoices_source_number"

    with pytest.raises(IntegrityError) as conflict, Session(engine) as session, session.begin():
        session.add(SchemaMapping(source_id=source_id, source_field="ccy", target_field="amount"))
    assert conflict.value.orig.diag.constraint_name == "uq_schema_mappings_source_field"

    with Session(engine) as session:
        assert len(session.scalars(select(Invoice)).all()) == 2
        assert session.scalars(select(SchemaMapping.default_value)).all() == ["INR", "INR"]


@pytest.mark.parametrize(
    ("field", "value", "sqlstate"),
    [
        ("source_id", None, "23502"),
        ("source_id", uuid4(), "23503"),
        ("invoice_number", None, "23502"),
        ("invoice_number", " \t", "23514"),
        ("vendor_name", None, "23502"),
        ("vendor_name", " ", "23514"),
        ("invoice_date", None, "23502"),
        ("due_date", date(2026, 1, 9), "23514"),
        ("amount", None, "23502"),
        ("amount", Decimal("-0.01"), "23514"),
        ("amount", Decimal("NaN"), "23514"),
        ("currency", "inr", "23514"),
        ("currency", "I1", "23514"),
        ("raw_payload", None, "23502"),
        ("raw_payload", ["not an object"], "23514"),
    ],
)
def test_invoice_constraints(
    engine: Engine, source_id: UUID, field: str, value: object, sqlstate: str
) -> None:
    values = invoice_values()
    values["source_id"] = source_id
    values[field] = value
    # Core bypasses ORM validators to exercise the actual database constraints.
    with pytest.raises(IntegrityError) as error, engine.begin() as connection:
        connection.execute(Invoice.__table__.insert(), values)
    assert error.value.orig.sqlstate == sqlstate


@pytest.mark.parametrize(
    ("field", "value", "sqlstate"),
    [
        ("source_id", None, "23502"),
        ("source_id", uuid4(), "23503"),
        ("source_field", None, "23502"),
        ("source_field", "\n", "23514"),
        ("target_field", None, "23502"),
        ("target_field", " ", "23514"),
        ("transformation", "run()", "23514"),
        ("is_required", None, "23502"),
    ],
)
def test_mapping_constraints(
    engine: Engine, source_id: UUID, field: str, value: object, sqlstate: str
) -> None:
    values: dict[str, object] = {
        "id": uuid4(),
        "source_id": source_id,
        "source_field": "Supplier",
        "target_field": "vendor_name",
        "transformation": "TRIM",
        "is_required": True,
    }
    values[field] = value
    # Use bound SQL to test the allowlist independently of SQLAlchemy's enum checking.
    statement = text(
        "INSERT INTO schema_mappings "
        "(id, source_id, source_field, target_field, transformation, is_required) "
        "VALUES (:id, :source_id, :source_field, :target_field, :transformation, :is_required)"
    )
    with pytest.raises(IntegrityError) as error, engine.begin() as connection:
        connection.execute(statement, values)
    assert error.value.orig.sqlstate == sqlstate


def test_orm_rejects_unknown_transformation(engine: Engine, source_id: UUID) -> None:
    mapping = SchemaMapping(
        source_id=source_id,
        source_field="name",
        target_field="vendor_name",
        transformation="str.strip(value)",
    )
    with pytest.raises(StatementError) as error, Session(engine) as session, session.begin():
        session.add(mapping)
    assert isinstance(error.value.orig, LookupError)


@pytest.mark.parametrize("child", [Invoice, SchemaMapping])
def test_source_deletion_is_restricted(
    engine: Engine, child: type[Invoice] | type[SchemaMapping]
) -> None:
    with Session(engine) as session, session.begin():
        source = DataSource(name="Referenced", source_type=SourceType.XML)
        if child is Invoice:
            source.invoices.append(Invoice(**invoice_values()))
        else:
            source.schema_mappings.append(
                SchemaMapping(source_field="total", target_field="amount")
            )
        session.add(source)
        session.flush()
        source_id = source.id

    with pytest.raises(IntegrityError) as error, Session(engine) as session, session.begin():
        source = session.get(DataSource, source_id)
        assert source is not None
        assert source.invoices or source.schema_mappings
        session.delete(source)
    assert error.value.orig.sqlstate == "23503"
    with Session(engine) as session:
        assert session.get(DataSource, source_id) is not None
        assert session.scalar(select(child.source_id)) == source_id


def test_financial_migration_preserves_phase_one_source(
    isolated_database: URL, migration_config: Config
) -> None:
    previous = "0001_data_sources"
    current = "0002_financial_etl_foundation"
    command.upgrade(migration_config, previous)
    engine = build_engine(isolated_database)
    try:
        with engine.begin() as connection:
            original = connection.execute(
                DataSource.__table__.insert()
                .values(name="Existing source", source_type="EXCEL")
                .returning(DataSource.__table__)
            ).one()
        for revision in (current, previous, current):
            if revision == previous:
                command.downgrade(migration_config, previous)
            else:
                command.upgrade(migration_config, current)
            tables = set(inspect(engine).get_table_names())
            assert "data_sources" in tables
            for table in ("invoices", "schema_mappings"):
                assert (table in tables) == (revision == current)
            with engine.connect() as connection:
                assert (
                    connection.scalar(text("SELECT version_num FROM alembic_version")) == revision
                )
                assert connection.execute(select(DataSource.__table__)).one() == original
        # Compare current ORM metadata only after exercising the historical 0002 boundary.
        command.upgrade(migration_config, "head")
        command.check(migration_config)
    finally:
        engine.dispose()
