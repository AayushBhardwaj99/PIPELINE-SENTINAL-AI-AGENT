from dataclasses import dataclass, field

from app.models.data_source import SourceType

type JSONValue = str | int | bool | None | list[JSONValue] | dict[str, JSONValue]


@dataclass(frozen=True, slots=True)
class ExtractedRecord:
    record_index: int
    raw_data: dict[str, JSONValue] = field(repr=False)
    row_number: int | None = None
    worksheet: str | None = None


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    source_type: SourceType
    source_name: str
    records: tuple[ExtractedRecord, ...]
    duration_ms: float
    metadata: dict[str, JSONValue]
    warnings: tuple[str, ...] = ()

    @property
    def record_count(self) -> int:
        return len(self.records)
