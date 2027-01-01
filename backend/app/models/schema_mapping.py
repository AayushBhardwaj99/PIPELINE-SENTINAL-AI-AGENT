from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.data_source import DataSource


class Transformation(StrEnum):
    """Stored rule identifiers. No executable expressions are accepted."""

    TRIM = "TRIM"
    UPPER = "UPPER"
    LOWER = "LOWER"


class SchemaMapping(Base):
    __tablename__ = "schema_mappings"
    __table_args__ = (
        UniqueConstraint("source_id", "source_field", name="uq_schema_mappings_source_field"),
        Index("ix_schema_mappings_source_target", "source_id", "target_field"),
        CheckConstraint("source_field ~ '[^[:space:]]'", name="ck_schema_mappings_source_nonblank"),
        CheckConstraint("target_field ~ '[^[:space:]]'", name="ck_schema_mappings_target_nonblank"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("data_sources.id", ondelete="RESTRICT"))
    source_field: Mapped[str] = mapped_column(String(255))
    target_field: Mapped[str] = mapped_column(String(100))
    transformation: Mapped[Transformation | None] = mapped_column(
        Enum(
            Transformation,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            name="ck_schema_mappings_transformation",
        )
    )
    is_required: Mapped[bool] = mapped_column(server_default=false())
    default_value: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    source: Mapped[DataSource] = relationship(back_populates="schema_mappings")
