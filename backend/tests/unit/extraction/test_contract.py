import json

import httpx
import pytest

from app.models.data_source import SourceType
from app.pipelines.extraction import APIEndpoint, ExtractionLimits, ExtractionResult, get_extractor
from app.pipelines.extraction.api_extractor import APIExtractor
from app.pipelines.extraction.csv_extractor import CSVExtractor
from app.pipelines.extraction.errors import (
    ExtractionLimitError,
    SourceReadError,
    UnsupportedSourceTypeError,
)
from app.pipelines.extraction.excel_extractor import ExcelExtractor
from app.pipelines.extraction.json_extractor import JSONExtractor
from app.pipelines.extraction.xml_extractor import XMLExtractor


@pytest.mark.parametrize(
    ("kind", "cls"),
    [
        (SourceType.CSV, CSVExtractor),
        (SourceType.EXCEL, ExcelExtractor),
        (SourceType.JSON, JSONExtractor),
        (SourceType.XML, XMLExtractor),
        (SourceType.REST_API, APIExtractor),
    ],
)
def test_factory_accepts_model_enum_and_exact_wire_value(kind, cls):
    assert isinstance(get_extractor(kind), cls)
    assert isinstance(get_extractor(kind.value), cls)


@pytest.mark.parametrize("kind", ["PDF", "csv", "XLSX", ""])
def test_unsupported_type(kind):
    with pytest.raises(UnsupportedSourceTypeError) as exc:
        get_extractor(kind)
    assert exc.value.code == "unsupported_source_type"


def test_all_formats_agree_and_have_json_compatible_records(samples):
    api = get_extractor(
        "REST_API",
        endpoints={
            "billing": APIEndpoint(url="https://billing.test", records_path="data.invoices")
        },
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=(samples / "api_response.json").read_bytes())
        ),
    )
    results = {
        kind: get_extractor(kind).extract(samples / f"invoices.{extension}")
        for kind, extension in [("CSV", "csv"), ("EXCEL", "xlsx"), ("JSON", "json"), ("XML", "xml")]
    }
    results["REST_API"] = api.extract("billing")
    expected = [
        {
            "bill_no": "000123",
            "supplier": "Fablefinch, Ltd",
            "amt": "25000.50",
            "issued_on": "2026-01-15",
        },
        {
            "bill_no": "000124",
            "supplier": "Étoile Paperworks",
            "amt": "4.05",
            "issued_on": "2026-01-16",
        },
    ]
    for kind, result in results.items():
        assert isinstance(result, ExtractionResult)
        assert result.source_type is SourceType(kind)
        assert result.source_name == (
            "billing"
            if kind == "REST_API"
            else "invoices." + {"EXCEL": "xlsx", "CSV": "csv", "JSON": "json", "XML": "xml"}[kind]
        )
        assert result.record_count == len(result.records) == 2
        assert result.duration_ms >= 0
        assert result.metadata and result.warnings == ()
        assert [r.record_index for r in result.records] == [1, 2]
        data = [r.raw_data for r in result.records]
        assert json.loads(json.dumps(data, allow_nan=False)) == expected
        assert "Fablefinch" not in repr(result)


@pytest.mark.parametrize(
    ("kind", "extension"), [("CSV", "csv"), ("EXCEL", "xlsx"), ("JSON", "json"), ("XML", "xml")]
)
def test_exact_byte_and_record_limits_then_overflow(samples, kind, extension):
    source = samples / f"invoices.{extension}"
    size = source.stat().st_size
    exact = ExtractionLimits(max_input_bytes=size, max_records=2)
    assert get_extractor(kind, limits=exact).extract(source).record_count == 2
    for limits in (ExtractionLimits(max_input_bytes=size - 1), ExtractionLimits(max_records=1)):
        with pytest.raises(ExtractionLimitError):
            get_extractor(kind, limits=limits).extract(source)


@pytest.mark.parametrize(
    "options",
    [
        {"max_records": 0},
        {"max_input_bytes": -1},
        {"max_cells": True},
        {"max_depth": 1.5},
        {"timeout_seconds": float("inf")},
        {"timeout_seconds": 0},
    ],
)
def test_invalid_configuration(options):
    with pytest.raises(ValueError):
        ExtractionLimits(**options)


def test_unreadable_file_hides_private_path(tmp_path):
    for path in (tmp_path, tmp_path / "private-missing.csv"):
        with pytest.raises(SourceReadError) as exc:
            get_extractor("CSV").extract(path)
        assert str(path) not in str(exc.value)


def test_no_financial_validation_or_state_retained_across_calls(samples):
    extractor = get_extractor("CSV")
    record = extractor.extract(samples / "business_invalid.csv").records[0]
    assert record.raw_data["amt"] == "-12.30"
    assert record.raw_data["issued_on"] == "2026-02-31"
    assert extractor.extract(samples / "empty.csv").record_count == 0
