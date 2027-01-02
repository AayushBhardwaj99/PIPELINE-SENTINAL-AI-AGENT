from datetime import date, datetime
from decimal import Context, Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.db.base import Base
from app.models.data_source import DataSource


class AmountError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def check_amount(value: Decimal) -> Decimal:
    """Shared guard for ORM assignment and bulk loading before PostgreSQL can round."""
    if not isinstance(value, Decimal):
        raise TypeError("Invoice amounts must be Decimal values")
    if not value.is_finite() or value < 0:
        raise AmountError("invalid_amount", "Amount must be finite and nonnegative")
    if value >= Decimal("1e16"):
        raise AmountError("amount_overflow", "Amount exceeds NUMERIC(18, 2)")
    exact = value.quantize(Decimal("0.01"), context=Context(prec=19))
    if value != exact:
        raise AmountError("amount_precision", "Amount must be exact to two decimal places")
    return exact


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("source_id", "invoice_number", name="uq_invoices_source_number"),
        Index("ix_invoices_source_date", "source_id", "invoice_date"),
        CheckConstraint("invoice_number ~ '[^[:space:]]'", name="ck_invoices_number_nonblank"),
        CheckConstraint("vendor_name ~ '[^[:space:]]'", name="ck_invoices_vendor_nonblank"),
        CheckConstraint("due_date >= invoice_date", name="ck_invoices_due_date"),
        CheckConstraint("amount >= 0 AND amount <> 'NaN'::numeric", name="ck_invoices_amount"),
        CheckConstraint("currency COLLATE \"C\" ~ '^[A-Z]{3}$'", name="ck_invoices_currency"),
        CheckConstraint("jsonb_typeof(raw_payload) = 'object'", name="ck_invoices_payload_object"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("data_sources.id", ondelete="RESTRICT"))
    invoice_number: Mapped[str] = mapped_column(String(100))
    vendor_name: Mapped[str] = mapped_column(String(255))
    invoice_date: Mapped[date]
    due_date: Mapped[date | None]
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2, asdecimal=True))
    currency: Mapped[str] = mapped_column(String(3), server_default="INR")
    raw_payload: Mapped[dict[str, object]] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    source: Mapped[DataSource] = relationship(back_populates="invoices")

    @validates("amount")
    def validate_amount(self, _key: str, value: Decimal) -> Decimal:
        check_amount(value)
        return value
