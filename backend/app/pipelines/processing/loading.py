"""PostgreSQL READ COMMITTED loading. The caller owns the batch transaction."""

from collections import defaultdict
from itertools import batched
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Invoice
from app.pipelines.extraction.models import JSONValue

from .models import BatchError, Status
from .validation import CanonicalInvoice

CHUNK_SIZE = 250


def _existing(session: Session, source_id: UUID, numbers: list[str]) -> dict[str, CanonicalInvoice]:
    # No raw payload, UUID or timestamps participate in business equality.
    query = (
        select(
            Invoice.invoice_number,
            Invoice.vendor_name,
            Invoice.invoice_date,
            Invoice.due_date,
            Invoice.amount,
            Invoice.currency,
        )
        .where(Invoice.source_id == source_id, Invoice.invoice_number.in_(numbers))
        .with_for_update(read=True)
    )
    return {
        row.invoice_number: CanonicalInvoice.model_validate(dict(row._mapping))
        for row in session.execute(query)
    }


def load_invoices(
    session: Session,
    source_id: UUID,
    valid: dict[int, CanonicalInvoice],
    payloads: list[dict[str, JSONValue]],
) -> dict[int, Status]:
    """Return provisional decisions by input offset. Never commit or update existing rows."""
    groups: dict[str, list[int]] = defaultdict(list)
    for offset, invoice in valid.items():
        groups[invoice.invoice_number].append(offset)

    decisions = {}
    # All writers visit unique keys in the same order, even across chunk boundaries.
    for numbers in batched(sorted(groups), CHUNK_SIZE):
        existing = _existing(session, source_id, list(numbers))
        candidates = {}
        for number in numbers:
            offsets = groups[number]
            first = valid[offsets[0]]
            if number not in existing and all(valid[i] == first for i in offsets):
                candidates[number] = dict(
                    source_id=source_id, raw_payload=payloads[offsets[0]], **first.model_dump()
                )

        inserted = set()
        if candidates:
            statement = (
                insert(Invoice)
                .values(list(candidates.values()))
                .on_conflict_do_nothing(constraint="uq_invoices_source_number")
                .returning(Invoice.invoice_number)
            )
            inserted = set(session.scalars(statement))
            # A concurrent insert can win after the first SELECT. A new statement gets
            # a fresh snapshot and compares the committed winner, never a guessed match.
            lost = candidates.keys() - inserted
            if lost:
                existing.update(_existing(session, source_id, sorted(lost)))
                if not lost <= existing.keys():
                    raise BatchError("concurrent_change", "Concurrent invoice no longer visible")

        for number in numbers:
            offsets = groups[number]
            for i in offsets:
                if number in inserted:
                    status = Status.INSERTED if i == offsets[0] else Status.SKIPPED_DUPLICATE
                elif existing.get(number) == valid[i]:
                    status = Status.SKIPPED_DUPLICATE
                else:
                    status = Status.REJECTED
                decisions[i] = status
    return decisions
