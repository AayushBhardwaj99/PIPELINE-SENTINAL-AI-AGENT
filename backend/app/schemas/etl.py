"""HTTP contracts deliberately separate from ORM objects and internal evidence."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, field_validator

from app.models import RunStatus, SourceType, Transformation
from app.pipelines.processing.models import Issue

type Label = Annotated[str, StringConstraints(min_length=1, max_length=255, pattern=r"^[^\x00]+$")]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class SourceCreate(RequestModel):
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=150, pattern=r"^[^\x00]+$"
        ),
    ]
    source_type: SourceType
    description: str | None = Field(default=None, max_length=1000, pattern=r"^[^\x00]*$")
    is_active: StrictBool = True


class SourceView(BaseModel, from_attributes=True):
    id: UUID
    name: str
    source_type: SourceType
    description: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MappingSpec(RequestModel, from_attributes=True):
    source_field: Label
    target_field: str = Field(min_length=1, max_length=100)
    transformation: Transformation | None = None
    is_required: StrictBool = False
    default_value: str | None = Field(default=None, max_length=255, pattern=r"^[^\x00]*$")

    @field_validator("source_field")
    @classmethod
    def check_label(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Blank source label")
        return value


class AliasRequest(RequestModel):
    alias: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")


class RunView(BaseModel, from_attributes=True):
    id: UUID
    source_id: UUID
    source_type: SourceType
    status: RunStatus
    started_at: datetime
    finished_at: datetime | None
    received_count: int | None
    inserted_count: int | None
    duplicate_count: int | None
    rejected_count: int | None
    error_stage: str | None
    error_code: str | None


class FailureView(BaseModel, from_attributes=True):
    record_index: int
    row_number: int | None
    worksheet: str | None
    issues: list[Issue]


class InvoiceView(BaseModel, from_attributes=True):
    id: UUID
    source_id: UUID
    invoice_number: str
    vendor_name: str
    invoice_date: date
    due_date: date | None
    amount: Decimal
    currency: str


class Page[T](BaseModel):
    items: list[T]
    limit: int
    offset: int
    has_more: bool


class ErrorView(BaseModel):
    detail: str
    run_id: UUID | None = None
