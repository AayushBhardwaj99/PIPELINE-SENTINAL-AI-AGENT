"""Backend-owned source configuration and controlled execution."""

from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO
from uuid import UUID

import httpx
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.models import DataSource, SchemaMapping, SourceType
from app.pipelines.extraction import APIEndpoint, ExtractionLimits
from app.pipelines.processing import ConfigurationError, DateFormat
from app.pipelines.processing.mapping import validate_mappings
from app.pipelines.runner import RunSummary, execute_pipeline
from app.schemas.etl import MappingSpec, SourceCreate, SourceView

FILE_TYPES = {
    SourceType.CSV: ".csv",
    SourceType.EXCEL: ".xlsx",
    SourceType.JSON: ".json",
    SourceType.XML: ".xml",
}
MAX_FILE_BYTES = ExtractionLimits().max_input_bytes
SAMPLE_ALIAS = "sample-invoices"


def register(session: Session, data: SourceCreate) -> SourceView:
    try:
        with session.begin():
            source = DataSource(**data.model_dump())
            session.add(source)
            session.flush()
            return SourceView.model_validate(source)
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise ConfigurationError("duplicate_source", "Source name already exists") from None
        raise


def get_source(session: Session, source_id: UUID, *, lock: bool = False) -> DataSource:
    source = session.get(DataSource, source_id, with_for_update=lock)
    if source is None:
        raise ConfigurationError("unknown_source", "Unknown source")
    return source


def replace_mappings(
    session: Session, source_id: UUID, specs: Sequence[MappingSpec]
) -> list[MappingSpec]:
    with session.begin():
        # The processor takes FOR SHARE on this same source before reading its rules.
        get_source(session, source_id, lock=True)
        rows = [SchemaMapping(source_id=source_id, **spec.model_dump()) for spec in specs]
        validate_mappings(rows, DateFormat.ISO)
        session.execute(delete(SchemaMapping).where(SchemaMapping.source_id == source_id))
        session.add_all(rows)
    return sorted(specs, key=lambda spec: spec.target_field)


def read_mappings(session: Session, source_id: UUID) -> list[MappingSpec]:
    get_source(session, source_id)
    rows = session.scalars(
        select(SchemaMapping)
        .where(SchemaMapping.source_id == source_id)
        .order_by(SchemaMapping.target_field, SchemaMapping.id)
        .limit(7)
    ).all()
    if len(rows) > 6:
        raise ConfigurationError("ambiguous_mapping", "Too many mappings")
    return [MappingSpec.model_validate(row) for row in rows]


def source_kind(sessions: sessionmaker[Session], source_id: UUID) -> SourceType:
    with sessions() as session:
        source = get_source(session, source_id)
        if not source.is_active:
            raise ConfigurationError("inactive_source", "Inactive source")
        return source.source_type


def sample_options() -> dict[str, object]:
    """A closed, offline registry for development. No client chooses the destination."""

    def sample_response(_: httpx.Request) -> httpx.Response:
        sample = Path(__file__).resolve().parents[2] / "scripts/samples/api_response.json"
        return httpx.Response(200, content=sample.read_bytes())

    return {
        "endpoints": {
            SAMPLE_ALIAS: APIEndpoint(
                url="https://billing.test/invoices", records_path="data.invoices"
            )
        },
        "transport": httpx.MockTransport(sample_response),
    }


def run_alias(sessions: sessionmaker[Session], source_id: UUID, alias: str) -> RunSummary:
    if alias != SAMPLE_ALIAS:
        raise ConfigurationError("unknown_alias", "Unknown endpoint alias")
    return execute_pipeline(
        source_id,
        alias,
        sessions,
        expected_type=SourceType.REST_API,
        extractor_options=sample_options(),
    )


def run_file(
    sessions: sessionmaker[Session], source_id: UUID, kind: SourceType, stream: BinaryIO
) -> RunSummary:
    # The generated path uses only a server-owned suffix, even on Windows.
    with TemporaryDirectory(prefix="sentinel-upload-") as directory:
        path = Path(directory) / ("input" + FILE_TYPES[kind])
        with path.open("wb") as target:
            while chunk := stream.read(64 * 1024):
                if target.tell() + len(chunk) > MAX_FILE_BYTES:
                    raise ConfigurationError("upload_too_large", "Input size exceeded")
                target.write(chunk)
        return execute_pipeline(source_id, path, sessions, expected_type=kind)
