import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.models.data_source import SourceType

from .base import Batch, FileExtractor, decode_utf8
from .errors import ExtractionLimitError, InvalidSourceFormatError, InvalidSourceStructureError
from .models import JSONValue


def _check_depth(text: str, maximum: int) -> None:
    """Bound container depth before json.loads, ignoring brackets inside strings."""
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > maximum:
                raise ExtractionLimitError("JSON nesting limit exceeded")
        elif char in "]}":
            depth -= 1


def _unique_object(pairs: list[tuple[str, JSONValue]]) -> dict[str, JSONValue]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise InvalidSourceStructureError("Duplicate JSON object key")
    return obj


def _decimal_text(token: str) -> str:
    # Keep the original scale and exponent spelling, including trailing zeros.
    if not Decimal(token).is_finite():
        raise InvalidSourceFormatError("Non-finite JSON number")
    return token


def _check_strings(value: JSONValue) -> None:
    # Escaped NULs and unpaired surrogates can survive Python's JSON decoder.
    if isinstance(value, str):
        if "\x00" in value or re.search(r"[\ud800-\udfff]", value):
            raise InvalidSourceFormatError("String cannot be represented in JSONB")
    elif isinstance(value, list):
        for item in value:
            _check_strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_strings(key)
            _check_strings(item)


def parse_records(data: bytes, batch: Batch, records_path: str | None) -> None:
    text = decode_utf8(data)
    _check_depth(text, batch.limits.max_depth)
    try:
        records = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_float=_decimal_text,
            parse_constant=_decimal_text,
        )
    except RecursionError:
        raise ExtractionLimitError("JSON parser depth exceeded") from None
    except (ValueError, InvalidOperation):
        raise InvalidSourceFormatError("Invalid JSON document or number") from None

    if records_path is not None:
        for part in records_path.split("."):
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", part):
                raise InvalidSourceStructureError("Invalid JSON records path")
            if not isinstance(records, dict) or part not in records:
                raise InvalidSourceStructureError("JSON records path not found")
            records = records[part]
    if not isinstance(records, list):
        raise InvalidSourceStructureError("Expected a JSON array of records")
    if len(records) > batch.limits.max_records:
        raise ExtractionLimitError("Record limit exceeded")
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise InvalidSourceStructureError(f"Expected an object at record {index}")
        _check_strings(record)
        batch.add(record)
    batch.metadata["records_path"] = records_path


@dataclass(frozen=True, kw_only=True)
class JSONExtractor(FileExtractor):
    source_type = SourceType.JSON
    records_path: str | None = None

    def _parse(self, data: bytes, batch: Batch) -> None:
        parse_records(data, batch, self.records_path)
