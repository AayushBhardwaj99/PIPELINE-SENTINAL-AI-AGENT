"""Local HTTP boundary for the ETL router only."""

import re
from contextlib import asynccontextmanager

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.pipelines.processing import ConfigurationError
from app.pipelines.runner import TrackingError
from app.services import etl

JSON_LIMIT = 16 * 1024
FORM_OVERHEAD = 16 * 1024
FILE_MEDIA = {
    ".csv": {"text/csv", "application/csv", "text/plain"},
    ".xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    ".json": {"application/json", "text/json", "text/plain"},
    ".xml": {"application/xml", "text/xml", "text/plain"},
}


def media_type(request: Request) -> str:
    return request.headers.get("content-type", "").partition(";")[0].strip().lower()


def bounded_request(request: Request, maximum: int) -> Request:
    """Count actual ASGI bytes before Starlette buffers JSON or spools form data."""
    size = 0
    declared = request.headers.get("content-length")
    if declared is not None:
        if not re.fullmatch(r"[0-9]{1,20}", declared):
            raise HTTPException(400, "invalid_length")
        if int(declared) > maximum:
            raise HTTPException(413, "body_too_large")

    async def receive():
        nonlocal size
        message = await request.receive()
        size += len(message.get("body", b""))
        if size > maximum:
            raise HTTPException(413, "body_too_large")
        return message

    return Request(request.scope, receive)


class LocalETLRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            settings = request.app.state.settings
            if settings.app_env == "production":
                raise HTTPException(403, "development_only")
            allowed_hosts = {"localhost", "127.0.0.1", "::1"}
            if settings.app_env == "test":
                allowed_hosts.add("testserver")
            if request.url.hostname not in allowed_hosts:
                raise HTTPException(403, "local_host_required")
            if request.method in {"POST", "PUT"}:
                origin = request.headers.get("origin")
                if (
                    origin
                    and origin != str(request.base_url).rstrip("/")
                    and origin not in {str(item).rstrip("/") for item in settings.cors_origins}
                ):
                    raise HTTPException(403, "origin_denied")
                if request.query_params or "authorization" in request.headers:
                    raise HTTPException(422, "unexpected_parameters")
                if len(request.headers.get("content-type", "")) > 1024:
                    raise HTTPException(400, "invalid_content_type")
                content_type = media_type(request)
                if content_type == "multipart/form-data" and self.name == "start_run":
                    maximum = etl.MAX_FILE_BYTES + FORM_OVERHEAD
                elif content_type == "application/json":
                    maximum = JSON_LIMIT
                else:
                    raise HTTPException(415, "unsupported_media_type")
                request = bounded_request(request, maximum)
            try:
                return await handler(request)
            except RequestValidationError:
                # The standard validation body can echo submitted values.
                raise HTTPException(422, "invalid_request") from None
            except ConfigurationError as error:
                status = {
                    "unknown_source": 404,
                    "inactive_source": 409,
                    "duplicate_source": 409,
                    "upload_too_large": 413,
                }.get(error.code, 422)
                raise HTTPException(status, error.code) from None
            except TrackingError as error:
                return JSONResponse(
                    {"detail": "tracking_failure", "run_id": str(error.run_id)}, 503
                )
            except SQLAlchemyError:
                raise HTTPException(503, "database_unavailable") from None

        return handle


class SingleFileParser(MultiPartParser):
    """Starlette's max_part_size applies only to non-file fields."""

    file_size = 0
    header_size = 0
    complete = False

    def _count_header(self, size: int) -> None:
        self.header_size += size
        if self.header_size > FORM_OVERHEAD:
            raise HTTPException(413, "multipart_headers_too_large")

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_field(data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_value(data, start, end)

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.file_size += end - start
        if self.file_size > etl.MAX_FILE_BYTES:
            raise HTTPException(413, "upload_too_large")
        super().on_part_data(data, start, end)

    def on_end(self) -> None:
        self.complete = True


@asynccontextmanager
async def uploaded_file(request: Request, suffix: str):
    async def complete_stream():
        async for chunk in request.stream():
            yield chunk
        # Raise inside parse() so it closes any unfinished spooled file too.
        if not parser.complete:
            raise MultiPartException("Incomplete multipart request")

    parser = SingleFileParser(request.headers, complete_stream(), max_files=1, max_fields=0)
    try:
        form = await parser.parse()
    except (MultiPartException, ValueError, LookupError):
        raise HTTPException(400, "invalid_multipart") from None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise HTTPException(400, "expected_one_file")
        name = upload.filename or ""
        if not name or len(name) > 255 or re.search(r"[\\/:\x00-\x1f]", name):
            raise HTTPException(422, "invalid_filename")
        declared = (upload.content_type or "").partition(";")[0].strip().lower()
        if not name.lower().endswith(suffix) or declared not in FILE_MEDIA[suffix] | {
            "",
            "application/octet-stream",
        }:
            raise HTTPException(415, "source_format_mismatch")
        yield upload.file
    finally:
        await form.close()
