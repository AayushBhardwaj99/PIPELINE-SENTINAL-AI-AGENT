import csv
from dataclasses import dataclass
from io import StringIO

from app.models.data_source import SourceType

from .base import Batch, FileExtractor, decode_utf8, headers
from .errors import ExtractionLimitError, InvalidSourceFormatError, InvalidSourceStructureError


@dataclass(frozen=True, kw_only=True)
class CSVExtractor(FileExtractor):
    source_type = SourceType.CSV
    delimiter: str = ","

    def _parse(self, data: bytes, batch: Batch) -> None:
        if len(self.delimiter) != 1 or self.delimiter in '"\r\n\x00':
            raise InvalidSourceFormatError("Expected a single valid CSV delimiter")
        reader = csv.reader(
            StringIO(decode_utf8(data), newline=""), delimiter=self.delimiter, strict=True
        )
        try:
            names = headers(next(reader, []), self.limits)
            batch.metadata.update(delimiter=self.delimiter, header_row=1, columns=len(names))
            while True:
                start_line = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                if len(row) != len(names):
                    raise InvalidSourceStructureError(f"Wrong column count at line {start_line}")
                batch.add_row(names, row, start_line)
        except csv.Error as error:
            if "field larger than field limit" in str(error):
                raise ExtractionLimitError("CSV parser field size limit exceeded") from None
            raise InvalidSourceFormatError(f"Malformed CSV near line {reader.line_num}") from None
