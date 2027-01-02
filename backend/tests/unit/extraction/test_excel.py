from datetime import date, datetime, time
from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from app.pipelines.extraction import ExtractionLimits, get_extractor
from app.pipelines.extraction.errors import (
    ExtractionLimitError,
    InvalidSourceFormatError,
    InvalidSourceStructureError,
)


@pytest.fixture
def workbook_file(tmp_path):
    def make(rows, *, extra_sheet=False):
        book = Workbook()
        sheet = book.active
        if extra_sheet:
            sheet.append(["first"])
            sheet = book.create_sheet("Bills")
        for row in rows:
            sheet.append(row)
        path = tmp_path / "book.xlsx"
        book.save(path)
        return path

    return make


def test_sheet_selection_physical_rows_dates_and_sparse_cells(workbook_file):
    path = workbook_file(
        [
            ["Export"],
            ["id", "issued", "paid", "clock", "active"],
            [],
            ["0007", date(2026, 1, 15), datetime(2026, 1, 15, 13, 22), time(12, 30), False],
            [8, None, "unparsed"],
        ],
        extra_sheet=True,
    )
    assert get_extractor("EXCEL").extract(path).metadata["worksheet"] == "Sheet"
    result = get_extractor("EXCEL", worksheet="Bills", header_row=2).extract(path)
    assert result.metadata["blank_rows"] == 1 and len(result.warnings) == 1
    assert [row.row_number for row in result.records] == [4, 5]
    assert [row.worksheet for row in result.records] == ["Bills", "Bills"]
    assert result.records[0].raw_data == {
        "id": "0007",
        "issued": "2026-01-15T00:00:00",
        "paid": "2026-01-15T13:22:00",
        "clock": "12:30:00",
        "active": False,
    }
    assert result.records[1].raw_data == {
        "id": 8,
        "issued": None,
        "paid": "unparsed",
        "clock": None,
        "active": None,
    }


def test_exact_stored_numeric_token_and_understated_dimensions(workbook_file):
    path = workbook_file([["amt"], [1.25]])
    # Simulate another producer. openpyxl's writer would round a Python float.
    with ZipFile(BytesIO(path.read_bytes())) as source, ZipFile(path, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                assert b"<v>1.25</v>" in data
                data = data.replace(b"<v>1.25</v>", b"<v>123456789012345678.00100</v>")
                data = data.replace(b"A1:A2", b"A1:A1")
            target.writestr(name, data)
    record = get_extractor("EXCEL").extract(path).records[0]
    assert record.raw_data["amt"] == "123456789012345678.00100"


@pytest.mark.parametrize(
    "options", [{"worksheet": "missing"}, {"header_row": 0}, {"header_row": 9}]
)
def test_invalid_selection(samples, options):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("EXCEL", **options).extract(samples / "invoices.xlsx")


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [["a", "a"]],
        [["a", " "]],
        [[None, "a"]],
        [[123]],
        [["a"], [1, 2]],
        [["a"], ["=1+1"]],
        [["amt"], ["#VALUE!"]],
    ],
)
def test_reject_invalid_cells(workbook_file, rows):
    with pytest.raises(InvalidSourceStructureError):
        get_extractor("EXCEL").extract(workbook_file(rows))


@pytest.mark.parametrize("extension", ["xls", "xlsm", "zip"])
def test_only_xlsx_even_when_contents_valid(tmp_path, samples, extension):
    path = tmp_path / f"book.{extension}"
    path.write_bytes((samples / "invoices.xlsx").read_bytes())
    with pytest.raises(InvalidSourceFormatError):
        get_extractor("EXCEL").extract(path)


def test_reject_corrupt_arbitrary_zip_and_vba(tmp_path, workbook_file):
    path = tmp_path / "invalid.xlsx"
    path.write_bytes(b"broken")
    extractor = get_extractor("EXCEL")
    with pytest.raises(InvalidSourceFormatError):
        extractor.extract(path)
    with ZipFile(path, "w") as archive:
        archive.writestr("data.txt", "empty")
    with pytest.raises(InvalidSourceFormatError):
        extractor.extract(path)
    path = workbook_file([["a"]])
    with ZipFile(path, "a") as archive:
        archive.writestr("xl/vbaProject.bin", b"")
    with pytest.raises(InvalidSourceFormatError):
        extractor.extract(path)


@pytest.mark.parametrize(
    "options",
    [
        {"max_archive_members": 1},
        {"max_excel_uncompressed_bytes": 100},
        {"max_cells": 8},
        {"max_columns": 3},
        {"max_excel_rows": 2},
    ],
)
def test_archive_and_sheet_limits(samples, options):
    with pytest.raises(ExtractionLimitError):
        get_extractor("EXCEL", limits=ExtractionLimits(**options)).extract(
            samples / "invoices.xlsx"
        )
