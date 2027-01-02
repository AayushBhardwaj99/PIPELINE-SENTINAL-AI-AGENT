"""Read plain XLSX worksheets while retaining stored numeric text."""

import warnings
from contextlib import closing
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml import ElementTree
from openpyxl import load_workbook
from openpyxl.cell.read_only import EmptyCell, ReadOnlyCell
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.worksheet._read_only import ReadOnlyWorksheet
from openpyxl.xml.constants import SHEET_MAIN_NS, XLSX

from app.models.data_source import SourceType

from .base import Batch, FileExtractor, headers
from .errors import (
    ExtractionError,
    ExtractionLimitError,
    InvalidSourceFormatError,
    InvalidSourceStructureError,
)
from .limits import ExtractionLimits
from .models import JSONValue

NS = "{" + SHEET_MAIN_NS + "}"


def _inspect_archive(archive: ZipFile, limits: ExtractionLimits) -> None:
    members = archive.infolist()
    if len(members) > limits.max_archive_members:
        raise ExtractionLimitError("Too many XLSX archive members")
    if sum(member.file_size for member in members) > limits.max_excel_uncompressed_bytes:
        raise ExtractionLimitError("XLSX archive expansion limit exceeded")
    names = {member.filename.lower() for member in members}
    if len(names) != len(members) or any(name.endswith("vbaproject.bin") for name in names):
        raise InvalidSourceFormatError("Ambiguous or macro-enabled workbook")
    for member in members:
        if member.flag_bits & 1 or member.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
            raise InvalidSourceFormatError("Unsupported XLSX archive encoding")
    manifest = ElementTree.fromstring(archive.read("[Content_Types].xml"), forbid_dtd=True)
    types = {part.get("ContentType", "") for part in manifest}
    if XLSX not in types or any("macroenabled" in t.lower() or "vba" in t.lower() for t in types):
        raise InvalidSourceFormatError("Expected a plain XLSX workbook")


def _inspect_sheet(archive: ZipFile, path: str, limits: ExtractionLimits) -> dict[str, str]:
    """Inspect actual cell coordinates before openpyxl expands sparse rows.

    Read decimal tokens from the XML so that returning a financial value never
    depends on openpyxl's conversion of a numeric cell to a Python float.
    """
    decimals: dict[str, str] = {}
    last_row = cells = 0
    with archive.open(path) as stream:
        for _, row in ElementTree.iterparse(stream, forbid_dtd=True):
            if row.tag != NS + "row":
                continue
            number = int(row.get("r", "0"))
            if number > limits.max_excel_rows:
                raise ExtractionLimitError("Worksheet row position limit exceeded")
            if number <= last_row:
                raise InvalidSourceStructureError("Missing or unordered worksheet row position")
            last_row = number
            last_column = 0
            for cell in row.iterfind(NS + "c"):
                cells += 1
                address = cell.attrib["r"]
                cell_row, column = coordinate_to_tuple(address)
                if cells > limits.max_cells or column > limits.max_columns:
                    raise ExtractionLimitError("Worksheet cell or column limit exceeded")
                if cell_row != number or column <= last_column:
                    raise InvalidSourceStructureError("Inconsistent worksheet cell positions")
                last_column = column
                if cell.find(NS + "f") is not None or cell.get("t") in {"f", "e"}:
                    raise InvalidSourceStructureError(f"Formula or error cell at row {number}")
                token = cell.findtext(NS + "v")
                if cell.get("t", "n") == "n" and token:
                    if not Decimal(token).is_finite():
                        raise InvalidSourceFormatError("Invalid worksheet number")
                    if any(char in token for char in ".eE"):
                        decimals[address.upper()] = token
            row.clear()
    return decimals


def _cell_value(cell: ReadOnlyCell | EmptyCell, decimals: dict[str, str]) -> JSONValue:
    value = cell.value
    if cell.data_type in {"f", "e"}:
        raise InvalidSourceStructureError("Formula or error cell is unsupported")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, float):
        return decimals[cell.coordinate]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    raise InvalidSourceStructureError("Unsupported worksheet cell type")


@dataclass(frozen=True, kw_only=True)
class ExcelExtractor(FileExtractor):
    source_type = SourceType.EXCEL
    worksheet: str | None = None
    header_row: int = 1

    def _parse(self, data: bytes, batch: Batch) -> None:
        if type(self.header_row) is not int or self.header_row < 1:
            raise InvalidSourceStructureError("Header row must be a positive integer")
        try:
            # Third-party warnings may quote source values from malformed workbooks.
            with ZipFile(BytesIO(data)) as archive, warnings.catch_warnings():
                _inspect_archive(archive, self.limits)
                warnings.simplefilter("ignore", UserWarning)
                workbook = load_workbook(
                    BytesIO(data), read_only=True, data_only=False, keep_links=False
                )
                with closing(workbook):
                    for sheet in workbook.worksheets:
                        if self.worksheet is None or sheet.title == self.worksheet:
                            self._read_sheet(archive, sheet, batch)
                            return
                    raise InvalidSourceStructureError("Worksheet not found")
        except ExtractionError:
            raise
        except Exception:
            # ZIP, XML and openpyxl raise many exceptions containing workbook data.
            raise InvalidSourceFormatError("Invalid or unsupported XLSX workbook") from None

    def _read_sheet(self, archive: ZipFile, sheet: ReadOnlyWorksheet, batch: Batch) -> None:
        # Inspect the resolved worksheet member and ignore potentially stale dimensions.
        decimals = _inspect_sheet(archive, sheet._worksheet_path, self.limits)
        sheet.reset_dimensions()
        rows = sheet.iter_rows(min_row=self.header_row)
        names = headers([cell.value for cell in next(rows, ())], self.limits)
        blanks = 0
        for number, row in enumerate(rows, self.header_row + 1):
            values = [_cell_value(cell, decimals) for cell in row]
            if all(value is None for value in values):
                blanks += 1
                continue
            if len(values) > len(names):
                raise InvalidSourceStructureError(f"Missing header at row {number}")
            values.extend([None] * (len(names) - len(values)))
            batch.add_row(names, values, number, sheet.title)
        batch.metadata.update(
            worksheet=sheet.title, header_row=self.header_row, columns=len(names), blank_rows=blanks
        )
        if blanks:
            batch.warnings.append(f"Skipped {blanks} empty worksheet row(s)")
