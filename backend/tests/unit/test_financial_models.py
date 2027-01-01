from decimal import Decimal

import pytest

from app.models import DataSource, Invoice, SchemaMapping, SourceType, Transformation


@pytest.mark.parametrize("amount", ["0.00", "0.01", "42.100", "9999999999999999.99"])
def test_exact_invoice_amount(amount: str) -> None:
    invoice = Invoice(amount=Decimal(amount))
    assert isinstance(invoice.amount, Decimal)
    assert invoice.amount == Decimal(amount)


def test_reject_float_assignment() -> None:
    invoice = Invoice(amount=Decimal("0.10"))
    with pytest.raises(TypeError, match="Decimal"):
        invoice.amount = 0.1
    assert invoice.amount == Decimal("0.10")


@pytest.mark.parametrize("amount", ["-0.01", "1.001", "1e16", "NaN", "Infinity", "-Infinity"])
def test_reject_unrepresentable_or_negative_amount(amount: str) -> None:
    with pytest.raises(ValueError):
        Invoice(amount=Decimal(amount))


def test_source_relationships_are_bidirectional() -> None:
    source = DataSource(name="Example", source_type=SourceType.CSV)
    invoice = Invoice(source=source)
    mapping = SchemaMapping(source_field="Vendor", target_field="vendor_name")
    source.schema_mappings.append(mapping)
    assert source.invoices == [invoice]
    assert mapping.source is source


def test_transformation_allowlist() -> None:
    assert {rule.value for rule in Transformation} == {"TRIM", "UPPER", "LOWER"}
    with pytest.raises(ValueError):
        Transformation("str.strip(value)")
