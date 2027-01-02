"""Local source configuration, tracked execution and bounded history projections."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.v1.etl_requests import LocalETLRoute, media_type, uploaded_file
from app.db.session import get_session
from app.models import DataSource, FailedRecord, Invoice, PipelineRun, RunStatus, SourceType
from app.schemas.etl import (
    AliasRequest,
    ErrorView,
    FailureView,
    InvoiceView,
    MappingSpec,
    Page,
    RunView,
    SourceCreate,
    SourceView,
)
from app.services import etl

router = APIRouter(
    route_class=LocalETLRoute,
    responses={
        code: {"model": ErrorView} for code in (400, 403, 404, 409, 413, 415, 422, 429, 503)
    },
)
Database = Annotated[Session, Depends(get_session)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


def page(session: Session, statement, limit: int, offset: int):
    rows = session.execute(statement.offset(offset).limit(limit + 1)).mappings().all()
    return {"items": rows[:limit], "limit": limit, "offset": offset, "has_more": len(rows) > limit}


@router.post("/data-sources", status_code=201)
def create_source(data: SourceCreate, session: Database) -> SourceView:
    return etl.register(session, data)


@router.get("/data-sources")
def list_sources(session: Database, limit: Limit = 25, offset: Offset = 0) -> Page[SourceView]:
    return page(
        session,
        select(DataSource.__table__).order_by(DataSource.created_at.desc(), DataSource.id),
        limit,
        offset,
    )


@router.get("/data-sources/{source_id}")
def source_details(source_id: UUID, session: Database) -> SourceView:
    return SourceView.model_validate(etl.get_source(session, source_id))


@router.put("/data-sources/{source_id}/mappings")
def configure_mappings(
    source_id: UUID,
    mappings: Annotated[list[MappingSpec], Body(min_length=1, max_length=6)],
    session: Database,
) -> list[MappingSpec]:
    """Atomically replace the entire mapping. Required invoice targets must be present."""
    return etl.replace_mappings(session, source_id, mappings)


@router.get("/data-sources/{source_id}/mappings")
def list_mappings(source_id: UUID, session: Database) -> list[MappingSpec]:
    return etl.read_mappings(session, source_id)


RUN_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            },
            "application/json": {
                "schema": AliasRequest.model_json_schema(),
                "example": {"alias": etl.SAMPLE_ALIAS},
            },
        },
    }
}


@router.post(
    "/data-sources/{source_id}/runs",
    status_code=201,
    openapi_extra=RUN_BODY,
    responses={
        503: {"model": RunView | ErrorView, "description": "Infrastructure or tracking failure"}
    },
)
async def start_run(source_id: UUID, request: Request, response: Response) -> RunView:
    """Upload a matching file or submit the offline REST alias. Inspect status even on 201."""
    slots = request.app.state.execution_slots
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "execution_busy")
    try:
        sessions = request.app.state.session_factory
        kind = await run_in_threadpool(etl.source_kind, sessions, source_id)
        if kind == SourceType.REST_API:
            if media_type(request) != "application/json":
                raise HTTPException(415, "expected_alias")
            try:
                command = AliasRequest.model_validate_json(await request.body())
            except ValidationError:
                raise HTTPException(422, "invalid_alias_request") from None
            result = await run_in_threadpool(etl.run_alias, sessions, source_id, command.alias)
        else:
            if media_type(request) != "multipart/form-data":
                raise HTTPException(415, "expected_upload")
            async with uploaded_file(request, etl.FILE_TYPES[kind]) as stream:
                result = await run_in_threadpool(etl.run_file, sessions, source_id, kind, stream)
        if result.error_code in {"database_failure", "unexpected_failure", "source_read_error"}:
            response.status_code = 503
        return RunView.model_validate(result)
    finally:
        slots.release()


@router.get("/pipeline-runs")
def list_runs(
    session: Database,
    source_id: UUID | None = None,
    status: RunStatus | None = None,
    limit: Limit = 25,
    offset: Offset = 0,
) -> Page[RunView]:
    statement = select(PipelineRun.__table__).order_by(
        PipelineRun.started_at.desc(), PipelineRun.id
    )
    if source_id is not None:
        statement = statement.where(PipelineRun.source_id == source_id)
    if status is not None:
        statement = statement.where(PipelineRun.status == status)
    return page(session, statement, limit, offset)


@router.get("/pipeline-runs/{run_id}")
def run_details(run_id: UUID, session: Database) -> RunView:
    run = session.get(PipelineRun, run_id)
    if run is None:
        raise HTTPException(404, "unknown_run")
    return RunView.model_validate(run)


@router.get("/pipeline-runs/{run_id}/failed-records")
def list_failures(
    run_id: UUID, session: Database, limit: Limit = 25, offset: Offset = 0
) -> Page[FailureView]:
    if session.get(PipelineRun, run_id) is None:
        raise HTTPException(404, "unknown_run")
    statement = (
        select(
            FailedRecord.record_index,
            FailedRecord.row_number,
            FailedRecord.worksheet,
            FailedRecord.issues,
        )
        .where(FailedRecord.run_id == run_id)
        .order_by(FailedRecord.record_index)
    )
    return page(session, statement, limit, offset)


@router.get("/invoices")
def list_invoices(
    session: Database, source_id: UUID | None = None, limit: Limit = 25, offset: Offset = 0
) -> Page[InvoiceView]:
    statement = select(
        Invoice.id,
        Invoice.source_id,
        Invoice.invoice_number,
        Invoice.vendor_name,
        Invoice.invoice_date,
        Invoice.due_date,
        Invoice.amount,
        Invoice.currency,
    ).order_by(Invoice.created_at.desc(), Invoice.id)
    if source_id is not None:
        statement = statement.where(Invoice.source_id == source_id)
    return page(session, statement, limit, offset)
