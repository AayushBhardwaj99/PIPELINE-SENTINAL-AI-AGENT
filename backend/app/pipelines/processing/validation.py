"""Pure canonical types shared by mapping preflight and record validation."""

import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError

from app.models.invoice import AmountError, check_amount


class DateFormat(StrEnum):
    ISO = "%Y-%m-%d"
    DAY_SLASH = "%d/%m/%Y"
    DAY_DASH = "%d-%m-%Y"


def parse_amount(value: object) -> Decimal:
    if isinstance(value, str):
        if len(value) > 128 or not re.fullmatch(
            r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value
        ):
            raise PydanticCustomError("invalid_amount", "Expected an unformatted decimal amount")
    elif type(value) not in (int, Decimal):
        raise PydanticCustomError("invalid_amount", "Expected decimal text, integer or Decimal")
    try:
        return check_amount(Decimal(value))
    except AmountError as exc:
        raise PydanticCustomError(exc.code, str(exc)) from None
    except InvalidOperation:
        raise PydanticCustomError("invalid_amount", "Invalid decimal amount") from None


def parse_date(value: object, info: ValidationInfo) -> date:
    policy = (info.context or {}).get("date_format", DateFormat.ISO)
    if isinstance(value, datetime):
        if value.tzinfo is None and value.time() == time.min:
            return value.date()
    elif isinstance(value, date):
        return value
    elif isinstance(value, str):
        if policy == DateFormat.ISO and value.endswith("T00:00:00"):
            value = value[:-9]
        if len(value) == 10 and value.isascii():
            try:
                return datetime.strptime(value, policy.value).date()
            except ValueError:
                pass
    raise PydanticCustomError("invalid_date", "Expected a valid date in the configured format")


def required_text(value: object, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\0" in value:
        raise PydanticCustomError(
            "invalid_text", f"Expected nonblank text up to {maximum} characters"
        )
    return value


def currency_code(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch("[A-Z]{3}", value):
        raise PydanticCustomError("invalid_currency", "Expected three uppercase ASCII letters")
    return value


type InvoiceDate = Annotated[date, BeforeValidator(parse_date)]


class CanonicalInvoice(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", hide_input_in_errors=True)

    invoice_number: Annotated[str, BeforeValidator(lambda v: required_text(v, 100))]
    vendor_name: Annotated[str, BeforeValidator(lambda v: required_text(v, 255))]
    invoice_date: InvoiceDate
    due_date: InvoiceDate | None = None
    amount: Annotated[Decimal, BeforeValidator(parse_amount)]
    currency: Annotated[str, BeforeValidator(currency_code)] = "INR"

    @field_validator("due_date")
    @classmethod
    def check_due_date(cls, value: date | None, info: ValidationInfo) -> date | None:
        issued = info.data.get("invoice_date")
        if issued and value and value < issued:
            raise PydanticCustomError("due_before_invoice", "Due date precedes invoice date")
        return value
