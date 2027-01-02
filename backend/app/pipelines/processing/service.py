"""One independently callable, transaction-owning processing operation."""

from collections.abc import Sequence
from time import perf_counter
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.models import DataSource, SchemaMapping
from app.pipelines.extraction import ExtractionLimits, ExtractionResult
from app.pipelines.extraction.models import JSONValue

from .loading import load_invoices
from .mapping import FIELDS, transform, validate_mappings
from .models import BatchError, ConfigurationError, Issue, Outcome, ProcessingResult, Status
from .validation import DateFormat

RAW_OBJECT = TypeAdapter(dict[str, JSONValue])
INVALID_PAYLOAD = Issue(
    stage="validation",
    code="invalid_raw_payload",
    message="Source record is outside the JSONB extraction contract",
)
CONFLICT = Issue(
    stage="loading",
    code="conflicting_duplicate",
    message="Different business values share this invoice identity",
    target_field="invoice_number",
)


def _safe_strings(value: JSONValue) -> bool:
    """PostgreSQL JSONB rejects NUL and unpaired surrogates, including in keys."""
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return "\0" not in value
    if isinstance(value, dict):
        return all(_safe_strings(k) and _safe_strings(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_safe_strings(item) for item in value)
    return True


def _configuration(
    session: Session, source_id: UUID, batch: ExtractionResult, policy: DateFormat
) -> Sequence[SchemaMapping]:
    source = session.get(DataSource, source_id, with_for_update={"read": True})
    if source is None:
        raise ConfigurationError("unknown_source", "Source does not exist")
    if not source.is_active:
        raise ConfigurationError("inactive_source", "Source is inactive")
    if source.source_type != batch.source_type:
        raise ConfigurationError("source_type_mismatch", "Extraction type does not match source")
    mappings = session.scalars(
        select(SchemaMapping)
        .where(SchemaMapping.source_id == source_id)
        .limit(len(FIELDS) + 1)
        .with_for_update(read=True)
    ).all()
    validate_mappings(mappings, policy)
    return mappings


def process_batch(
    source_id: UUID,
    batch: ExtractionResult,
    session_factory: sessionmaker[Session],
    *,
    date_format: DateFormat = DateFormat.ISO,
) -> ProcessingResult:
    """Accept a Step 2 result. Only return successful counts after commit."""
    start = perf_counter()
    if batch.record_count > ExtractionLimits().max_records:
        raise BatchError("batch_limit", "Processing record limit exceeded")
    if not isinstance(date_format, DateFormat):
        raise ConfigurationError("invalid_date_policy", "Choose a supported date format")
    try:
        with session_factory.begin() as session:
            mappings = _configuration(session, source_id, batch, date_format)
            payloads = []
            valid = {}
            issues = {}
            for i, record in enumerate(batch.records):
                # Strict recursive validation builds independent dictionaries and lists.
                try:
                    raw = RAW_OBJECT.validate_python(record.raw_data, strict=True)
                except ValidationError:
                    # An out-of-contract caller may have supplied arbitrary Python
                    # objects. Retain the position without copying those objects.
                    payloads.append({})
                    issues[i] = (INVALID_PAYLOAD,)
                    continue
                payloads.append(raw)
                if not _safe_strings(raw):
                    issues[i] = (INVALID_PAYLOAD,)
                    continue
                invoice, errors = transform(raw, mappings, date_format)
                if invoice is None:
                    issues[i] = errors
                else:
                    valid[i] = invoice

            decisions = load_invoices(session, source_id, valid, payloads)
            outcomes = []
            for i, record in enumerate(batch.records):
                status = Status.REJECTED if i in issues else decisions[i]
                errors = issues.get(i, ())
                if status == Status.REJECTED and not errors:
                    errors = (CONFLICT,)
                outcomes.append(
                    Outcome(
                        record_index=record.record_index,
                        row_number=record.row_number,
                        worksheet=record.worksheet,
                        raw_payload=payloads[i],
                        status=status,
                        errors=errors,
                    )
                )
    except SQLAlchemyError:
        raise BatchError("database_failure", "Invoice transaction failed") from None
    except ValidationError:
        raise BatchError(
            "invalid_batch_data", "Data outside the extraction or storage contract"
        ) from None

    return ProcessingResult(
        source_id=source_id, outcomes=tuple(outcomes), duration_ms=(perf_counter() - start) * 1000
    )
