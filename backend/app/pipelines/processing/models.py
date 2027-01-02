"""Processing results contain positions and safe errors. Payloads stay internal."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.pipelines.extraction.models import JSONValue


class BatchError(Exception):
    """Failure of the whole call. No committed counts are available."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ConfigurationError(BatchError):
    pass


class Status(StrEnum):
    INSERTED = "INSERTED"
    SKIPPED_DUPLICATE = "SKIPPED_DUPLICATE"
    REJECTED = "REJECTED"


class Issue(BaseModel, frozen=True):
    stage: str
    code: str
    message: str
    source_field: str | None = None
    target_field: str | None = None


class Outcome(BaseModel, frozen=True):
    record_index: int
    row_number: int | None
    worksheet: str | None
    status: Status
    errors: tuple[Issue, ...] = ()
    raw_payload: dict[str, JSONValue] = Field(exclude=True, repr=False)


class ProcessingResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_id: UUID
    duration_ms: float
    outcomes: tuple[Outcome, ...]

    @computed_field
    @property
    def received_count(self) -> int:
        return len(self.outcomes)

    @computed_field
    @property
    def inserted_count(self) -> int:
        return sum(row.status == Status.INSERTED for row in self.outcomes)

    @computed_field
    @property
    def duplicate_count(self) -> int:
        return sum(row.status == Status.SKIPPED_DUPLICATE for row in self.outcomes)

    @computed_field
    @property
    def rejected_count(self) -> int:
        return sum(row.status == Status.REJECTED for row in self.outcomes)
