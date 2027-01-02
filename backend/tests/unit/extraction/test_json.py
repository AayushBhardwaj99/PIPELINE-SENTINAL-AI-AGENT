import pytest

from app.pipelines.extraction import ExtractionLimits, get_extractor
from app.pipelines.extraction.errors import (
    ExtractionLimitError,
    InvalidSourceFormatError,
    InvalidSourceStructureError,
)


def test_nested_precise_decimal_text_and_native_types(source_file):
    path = source_file(
        '{"data":{"invoice-list":[{"amt":12345678901234567890.012300, "fields":'
        '[null,true,1,{"a b":-2.50e+02}]}]}}'
    )
    result = get_extractor("JSON", records_path="data.invoice-list").extract(path)
    assert result.metadata["records_path"] == "data.invoice-list"
    record = result.records[0]
    assert record.row_number is None
    assert record.raw_data == {
        "amt": "12345678901234567890.012300",
        "fields": [None, True, 1, {"a b": "-2.50e+02"}],
    }


def test_invalid_document(samples):
    with pytest.raises(InvalidSourceFormatError):
        get_extractor("JSON").extract(samples / "invalid.json")


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", r'"\u0000"', r'"\ud800"'])
def test_reject_non_jsonb_values(source_file, token):
    with pytest.raises(InvalidSourceFormatError):
        get_extractor("JSON").extract(source_file('[{"v":' + token + "}]"))


@pytest.mark.parametrize(
    "data",
    [
        "null",
        "5",
        "{}",
        '{"invoices":[]}',
        "[{},false]",
        '[{"obj":{"a":1,"a":2}}]',
        r'[{"a":1,"\u0061":2}]',
    ],
)
def test_reject_unsupported_structure_and_duplicate_keys(source_file, data):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("JSON").extract(source_file(data))


@pytest.mark.parametrize(
    "path",
    [
        "",
        "data..invoices",
        "data.missing",
        "data.invoices[0]",
        "data.get()",
        "data",
    ],
)
def test_paths_are_only_explicit_object_keys(samples, path):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("JSON", records_path=path).extract(samples / "api_response.json")


def test_depth_counts_containers_but_ignores_escaped_string_content(source_file):
    parser = get_extractor("JSON", limits=ExtractionLimits(max_depth=2))
    assert parser.extract(source_file("[]")).record_count == 0
    path = source_file(r'[{"data":"abc\"[[{{\\"}]')
    assert parser.extract(path).records[0].raw_data["data"] == 'abc"[[{{\\'
    with pytest.raises(ExtractionLimitError):
        parser.extract(source_file('[{"a":[]}]'))
