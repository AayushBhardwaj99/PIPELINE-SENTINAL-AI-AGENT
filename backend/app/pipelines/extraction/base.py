from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import ClassVar

from app.models.data_source import SourceType

from .errors import (
    ExtractionLimitError,
    InvalidSourceFormatError,
    InvalidSourceStructureError,
    SourceReadError,
)
from .limits import ExtractionLimits
from .models import ExtractedRecord, ExtractionResult, JSONValue


@dataclass
class Batch:
    """Per-call state. A failed read never returns a partially accumulated batch."""

    limits: ExtractionLimits
    records: list[ExtractedRecord] = field(default_factory=list)
    metadata: dict[str, JSONValue] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def add(
        self,
        data: dict[str, JSONValue],
        *,
        row_number: int | None = None,
        worksheet: str | None = None,
    ) -> None:
        if len(self.records) >= self.limits.max_records:
            raise ExtractionLimitError("Record limit exceeded")
        self.records.append(ExtractedRecord(len(self.records) + 1, data, row_number, worksheet))

    def add_row(
        self,
        names: list[str],
        values: Sequence[JSONValue],
        row_number: int,
        worksheet: str | None = None,
    ) -> None:
        if (len(self.records) + 1) * len(names) > self.limits.max_cells:
            raise ExtractionLimitError("Tabular cell limit exceeded")
        self.add(dict(zip(names, values, strict=True)), row_number=row_number, worksheet=worksheet)


@dataclass(frozen=True, kw_only=True)
class Extractor(ABC):
    source_type: ClassVar[SourceType]
    limits: ExtractionLimits = ExtractionLimits()

    def extract(self, source: str | Path) -> ExtractionResult:
        start = perf_counter()
        batch = Batch(self.limits)
        name = self._read(source, batch)
        return ExtractionResult(
            self.source_type,
            name,
            tuple(batch.records),
            (perf_counter() - start) * 1000,
            batch.metadata,
            tuple(batch.warnings),
        )

    @abstractmethod
    def _read(self, source: str | Path, batch: Batch) -> str:
        """Populate a new batch and return the public source name."""


class FileExtractor(Extractor):
    def _read(self, source: str | Path, batch: Batch) -> str:
        path = Path(source)
        if self.source_type == SourceType.EXCEL and path.suffix.lower() != ".xlsx":
            raise InvalidSourceFormatError("Only XLSX workbooks are supported")
        try:
            if not path.is_file():
                raise SourceReadError("A regular source file is required")
            with path.open("rb") as stream:
                data = stream.read(self.limits.max_input_bytes + 1)
        except (OSError, ValueError):
            raise SourceReadError("Cannot read the source file") from None
        if len(data) > self.limits.max_input_bytes:
            raise ExtractionLimitError("Input file byte limit exceeded")
        batch.metadata["input_bytes"] = len(data)
        self._parse(data, batch)
        return path.name

    @abstractmethod
    def _parse(self, data: bytes, batch: Batch) -> None:
        """Parse a bounded byte buffer from a trusted local path."""


def decode_utf8(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidSourceFormatError("Expected UTF-8 input") from None
    if "\x00" in text:
        raise InvalidSourceFormatError("NUL characters are unsupported")
    return text


def headers(values: list[object], limits: ExtractionLimits) -> list[str]:
    if len(values) > limits.max_columns:
        raise ExtractionLimitError("Column limit exceeded")
    if not values:
        raise InvalidSourceStructureError("Missing header row")
    names = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise InvalidSourceStructureError("Each header must be nonblank text")
        names.append(value)
    if len(set(names)) != len(names):
        raise InvalidSourceStructureError("Duplicate header")
    return names
