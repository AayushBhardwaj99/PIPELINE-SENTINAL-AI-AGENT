"""Pure validation, mapping preflight and deterministic transformation."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext

import pytest
from pydantic import ValidationError

from app.models import SchemaMapping, Transformation
from app.pipelines.processing import CanonicalInvoice, ConfigurationError, DateFormat
from app.pipelines.processing.mapping import transform, validate_mappings
from app.pipelines.processing.validation import parse_amount


@pytest.fixture
def mappings():
    return [
        SchemaMapping(source_field="id", target_field="invoice_number", is_required=True),
        SchemaMapping(source_field="name", target_field="vendor_name"),
        SchemaMapping(source_field="date", target_field="invoice_date"),
        SchemaMapping(source_field="amt", target_field="amount"),
        SchemaMapping(source_field="ccy", target_field="currency"),
        SchemaMapping(source_field="due", target_field="due_date"),
    ]


@pytest.fixture
def raw():
    return {"id": "0007", "name": "Synthetic", "date": "2026-12-31", "amt": "0.10"}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("100.100", "100.10"),
        (Decimal("0.20"), "0.20"),
        (42, "42.00"),
        (0, "0.00"),
        ("0.000", "0.00"),
        ("1.23e2", "123.00"),
        ("9999999999999999.99", "9999999999999999.99"),
    ],
)
def test_exact_amount_independent_of_caller_precision(value, expected):
    with localcontext() as context:
        context.prec = 5
        parsed = parse_amount(value)
    assert isinstance(parsed, Decimal)
    assert str(parsed) == expected


@pytest.mark.parametrize(
    "value",
    [
        "-1",
        -1,
        False,
        True,
        0.1,
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        "NaN",
        "Inf",
        "10,000.00",
        "1.234,00",
        "$1.00",
        " 1",
        "1.",
        ".2",
        "1_0",
        "",
        None,
        {},
        [],
        "10000000000000000",
        "9999999999999999.999",
        "1e-3",
        "1e99999999999999999999",
    ],
)
def test_ambiguous_or_unrepresentable_money_rejected(value):
    with pytest.raises(ValueError):
        parse_amount(value)


@pytest.mark.parametrize(
    ("label", "value", "code"),
    [
        ("id", 123, "invalid_invoice_number"),
        ("id", "a" * 101, "invalid_invoice_number"),
        ("id", " ", "missing_required_source"),
        ("name", "  ", "invalid_vendor_name"),
        ("name", "b" * 256, "invalid_vendor_name"),
        ("name", {}, "invalid_vendor_name"),
        ("ccy", "usd", "invalid_currency"),
        ("ccy", "ÉUR", "invalid_currency"),
        ("ccy", "AB", "invalid_currency"),
        ("ccy", None, "invalid_currency"),
        ("date", "2026-02-31", "invalid_invoice_date"),
        ("date", "01/02/2026", "invalid_invoice_date"),
        ("date", "2026-12-31T14:00:00", "invalid_invoice_date"),
        ("date", "2026-12-31T00:00:00Z", "invalid_invoice_date"),
        ("date", datetime(2026, 12, 31, tzinfo=UTC), "invalid_invoice_date"),
        ("due", "2026-12-30", "due_before_invoice"),
        ("due", "wrong", "invalid_due_date"),
        ("amt", "10000000000000000.00", "amount_overflow"),
        ("amt", "0.001", "amount_precision"),
        ("amt", True, "invalid_amount"),
        ("amt", 0.1, "invalid_amount"),
    ],
)
def test_sanitized_field_failures(raw, mappings, label, value, code):
    raw[label] = value
    invoice, errors = transform(raw, mappings, DateFormat.ISO)
    assert invoice is None
    assert len(errors) == 1 and errors[0].code == code
    assert errors[0].source_field == label and errors[0].target_field
    assert "Synthetic" not in repr(errors)


@pytest.mark.parametrize(
    ("policy", "value", "expected"),
    [
        (DateFormat.ISO, "2026-01-01", date(2026, 1, 1)),
        (DateFormat.ISO, "2026-01-01T00:00:00", date(2026, 1, 1)),
        (DateFormat.ISO, datetime(2026, 1, 1), date(2026, 1, 1)),
        (DateFormat.DAY_SLASH, "01/02/2026", date(2026, 2, 1)),
        (DateFormat.DAY_DASH, "31-12-2026", date(2026, 12, 31)),
    ],
)
def test_one_date_policy_per_call(raw, mappings, policy, value, expected):
    invoice, errors = transform(dict(raw, date=value, due=None), mappings, policy)
    assert not errors
    assert invoice.invoice_date == expected and type(invoice.invoice_date) is date
    assert invoice.due_date is None
    assert invoice.invoice_number == "0007" and invoice.currency == "INR"
    assert json.loads(invoice.model_dump_json())["amount"] == "0.10"


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        (Transformation.TRIM, "MiXeD"),
        (Transformation.UPPER, " MIXED "),
        (Transformation.LOWER, " mixed "),
    ],
)
def test_rule_does_not_mutate_input(mappings, raw, rule, expected):
    mappings[1].transformation = rule
    validate_mappings(mappings, DateFormat.ISO)
    raw["name"] = " MiXeD "
    invoice, errors = transform(raw, mappings, DateFormat.ISO)
    assert not errors and invoice.vendor_name == expected
    assert raw["name"] == " MiXeD "


@pytest.mark.parametrize("value", [123, False, [], {}])
def test_no_string_coercion(mappings, raw, value):
    mappings[1].transformation = Transformation.TRIM
    _, errors = transform(dict(raw, name=value), mappings, DateFormat.ISO)
    assert errors[0].code == "unsupported_value_type"


@pytest.mark.parametrize(
    ("attribute", "value", "code"),
    [
        ("target_field", "amount", "ambiguous_mapping"),
        ("source_field", "id", "ambiguous_mapping"),
        ("target_field", "untrusted", "unsupported_target"),
        ("transformation", "other()", "unsupported_rule"),
        ("default_value", " ", "invalid_default"),
    ],
)
def test_invalid_mapping_is_a_configuration_failure(mappings, attribute, value, code):
    setattr(mappings[1], attribute, value)
    with pytest.raises(ConfigurationError) as failure:
        validate_mappings(mappings, DateFormat.ISO)
    assert failure.value.code == code


def test_no_inferred_mappings(mappings):
    with pytest.raises(ConfigurationError) as failure:
        validate_mappings(mappings[1:], DateFormat.ISO)
    assert failure.value.code == "missing_mapping"


def test_required_default_is_used_only_for_absence(mappings, raw):
    currency = mappings[4]
    currency.default_value = "eur"
    currency.is_required = True
    currency.transformation = Transformation.UPPER
    validate_mappings(mappings, DateFormat.ISO)
    assert transform(raw, mappings, DateFormat.ISO)[0].currency == "EUR"
    assert transform(dict(raw, ccy="usd"), mappings, DateFormat.ISO)[0].currency == "USD"
    for value in (None, "", "  "):
        assert (
            transform(dict(raw, ccy=value), mappings, DateFormat.ISO)[1][0].code
            == "missing_required_source"
        )


def test_explicit_null_and_blank_are_distinct(mappings, raw):
    mappings[-1].default_value = "2027-01-01"
    validate_mappings(mappings, DateFormat.ISO)
    assert transform(raw, mappings, DateFormat.ISO)[0].due_date == date(2027, 1, 1)
    assert transform(dict(raw, due=None), mappings, DateFormat.ISO)[0].due_date is None
    assert transform(dict(raw, due=""), mappings, DateFormat.ISO)[1][0].code == "invalid_due_date"


def test_case_sensitive_missing_and_missing_canonical_field(mappings, raw):
    raw["ID"] = raw.pop("id")
    assert transform(raw, mappings, DateFormat.ISO)[1][0].code == "missing_required_source"
    mappings[0].is_required = False
    assert transform(raw, mappings, DateFormat.ISO)[1][0].code == "missing_canonical_field"


def test_canonical_model_rejects_extra_fields():
    with pytest.raises(ValidationError):
        CanonicalInvoice(
            invoice_number="001",
            invoice_date=date.today(),
            amount=1,
            vendor_name="Synthetic",
            extra_field="unexpected",
        )
