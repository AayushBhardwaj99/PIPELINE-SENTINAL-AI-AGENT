"""ETL HTTP boundaries that should never need a live database."""

import asyncio
from tempfile import SpooledTemporaryFile
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.formparsers import MultiPartParser
from starlette.requests import Request

from app.api.v1.etl_requests import JSON_LIMIT, bounded_request
from app.core.config import Settings
from app.main import create_app
from app.models import SourceType
from app.services import etl
from scripts.synthetic_invoices import expected_counts, synthetic_csv

SOURCES = "/api/v1/data-sources"


@pytest.fixture
def client(monkeypatch):
    settings = Settings(_env_file=None, app_env="test", gemini_api_key="")
    with TestClient(create_app(settings)) as http:
        monkeypatch.setattr(etl, "source_kind", lambda *args: SourceType.CSV)
        yield http


@pytest.mark.parametrize(
    "body",
    [
        {"name": " ", "source_type": "CSV"},
        {"name": "x" * 151, "source_type": "CSV"},
        {"name": "abc", "source_type": "private-marker"},
        {"name": "abc", "source_type": "JSON", "token": "private-marker"},
        {"name": "abc", "source_type": "CSV", "is_active": "false"},
        {"name": "abc", "source_type": "CSV", "description": "\0"},
    ],
)
def test_reject_invalid_source_without_echo(client, body):
    response = client.post(SOURCES, json=body)
    assert response.status_code == 422
    assert response.json() == {"detail": "invalid_request"}


def test_openapi_contracts_and_no_raw_schemas(client):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    for url, methods in {
        SOURCES: {"get", "post"},
        SOURCES + "/{source_id}": {"get"},
        SOURCES + "/{source_id}/mappings": {"get", "put"},
        SOURCES + "/{source_id}/runs": {"post"},
        "/api/v1/pipeline-runs": {"get"},
        "/api/v1/pipeline-runs/{run_id}": {"get"},
        "/api/v1/pipeline-runs/{run_id}/failed-records": {"get"},
        "/api/v1/invoices": {"get"},
    }.items():
        assert set(paths[url]) == methods
    body = paths[SOURCES + "/{source_id}/runs"]["post"]["requestBody"]
    assert set(body["content"]) == {"multipart/form-data", "application/json"}
    schemas = schema["components"]["schemas"]
    assert schemas["InvoiceView"]["properties"]["amount"]["type"] == "string"
    assert "raw_payload" not in str(schemas)
    assert "authorization" not in str(schemas).lower()


def test_development_boundaries(client):
    assert (
        client.post(SOURCES, json={}, headers={"Origin": "https://other.invalid"}).status_code
        == 403
    )
    assert client.get(SOURCES, headers={"Host": "external.invalid"}).status_code == 403
    assert (
        client.post(SOURCES, json={}, headers={"Authorization": "private-marker"}).status_code
        == 422
    )
    client.app.state.settings.app_env = "production"
    assert client.get(SOURCES).status_code == 403
    assert client.get("/api/v1/health/live").status_code == 200


def test_json_budget_and_malformed_body(client):
    assert client.post(SOURCES, json={"name": "x" * JSON_LIMIT}).status_code == 413
    bad = client.post(
        SOURCES, content=b'{"private-marker":', headers={"content-type": "application/json"}
    )
    assert bad.status_code == 422 and "private-marker" not in bad.text


@pytest.mark.parametrize("headers", [[], [(b"content-length", b"1")]])
def test_stream_stops_at_first_over_limit_chunk(headers):
    async def exercise():
        chunks = iter([b"ab", b"cd", b"unread"])

        async def receive():
            return {"type": "http.request", "body": next(chunks), "more_body": True}

        request = bounded_request(Request({"type": "http", "headers": headers}, receive), 3)
        with pytest.raises(HTTPException) as failure:
            await request.body()
        assert failure.value.status_code == 413
        assert next(chunks) == b"unread"

    asyncio.run(exercise())


@pytest.mark.parametrize("truncated", [True, False])
def test_spooled_files_close_on_truncation_or_size_error(client, monkeypatch, truncated):
    files = []

    class TrackedSpool(SpooledTemporaryFile):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            files.append(self)

    monkeypatch.setattr("starlette.formparsers.SpooledTemporaryFile", TrackedSpool)
    monkeypatch.setattr(MultiPartParser, "spool_max_size", 4)
    monkeypatch.setattr(etl, "MAX_FILE_BYTES", 64 if truncated else 8)
    data = b'--form\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
    data += b"abcde" * 10
    if not truncated:
        data += b"\r\n--form--\r\n"
    response = client.post(
        f"{SOURCES}/{uuid4()}/runs",
        content=data,
        headers={"content-type": "multipart/form-data; boundary=form"},
    )
    assert response.status_code == (400 if truncated else 413)
    assert len(files) == 1 and files[0].closed


def test_deterministic_dataset_and_bounds():
    assert synthetic_csv(137) == synthetic_csv(137)
    assert synthetic_csv(137, seed=42) != synthetic_csv(137)
    assert expected_counts(137) == (127, 4, 6)
    assert len(synthetic_csv(137).splitlines()) == 138
    for size in (0, 10001):
        with pytest.raises(ValueError):
            synthetic_csv(size)
