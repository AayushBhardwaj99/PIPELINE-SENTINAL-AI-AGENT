import pytest

from app.pipelines.extraction import ExtractionLimits, get_extractor
from app.pipelines.extraction.errors import (
    ExtractionLimitError,
    InvalidSourceFormatError,
    InvalidSourceStructureError,
)


def test_bom_quoting_custom_delimiter_and_first_physical_line(source_file):
    source = source_file('\ufeffid; Vendor ;amt;note\r\n0001;"A; ""B""\r\nC";0.0100;\r\n2;é;;x')
    result = get_extractor("CSV", delimiter=";").extract(source)
    assert result.metadata["columns"] == 4
    assert [record.row_number for record in result.records] == [2, 4]
    assert result.records[0].raw_data == {
        "id": "0001",
        " Vendor ": 'A; "B"\r\nC',
        "amt": "0.0100",
        "note": "",
    }
    assert result.records[1].raw_data["amt"] == ""


@pytest.mark.parametrize("name", ["duplicate_headers.csv", "missing_columns.csv"])
def test_rejects_bad_sample(samples, name):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("CSV").extract(samples / name)


@pytest.mark.parametrize("data", ["", "\n", "a,  \n", "a\n1,2", "a\n1\n\n", "a,a\n"])
def test_header_and_width_errors(source_file, data):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("CSV").extract(source_file(data))


@pytest.mark.parametrize("data", [b"id\n\xff", 'id\n"unfinished', 'id\n"quoted"x', "id\n\x00"])
def test_invalid_format(source_file, data):
    with pytest.raises(InvalidSourceFormatError):
        get_extractor("CSV").extract(source_file(data))


@pytest.mark.parametrize("delimiter", ["||", "\n", '"'])
def test_rejects_invalid_delimiter(samples, delimiter):
    with pytest.raises(InvalidSourceFormatError):
        get_extractor("CSV", delimiter=delimiter).extract(samples / "invoices.csv")


@pytest.mark.parametrize("options", [{"max_cells": 7}, {"max_columns": 3}])
def test_limits_on_wide_tables(samples, options):
    with pytest.raises(ExtractionLimitError):
        get_extractor("CSV", limits=ExtractionLimits(**options)).extract(samples / "invoices.csv")
