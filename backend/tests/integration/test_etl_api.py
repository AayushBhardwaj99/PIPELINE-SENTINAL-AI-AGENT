"""End-to-end local ETL HTTP tests using only the disposable PostgreSQL fixture."""

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app
from app.models import DataSource, FailedRecord, Invoice, PipelineRun
from app.pipelines.extraction import APIEndpoint
from app.pipelines.runner import TrackingError
from app.services import etl
from scripts.synthetic_invoices import MAPPINGS, synthetic_csv

pytestmark = pytest.mark.integration
SAMPLES = Path(__file__).resolve().parents[2] / "scripts/samples"
SOURCES = "/api/v1/data-sources"
RUNS = "/api/v1/pipeline-runs"
INVOICES = "/api/v1/invoices"


@pytest.fixture
def client(isolated_database, migrations):
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_host_override=None,
        database_url=SecretStr(isolated_database.render_as_string(hide_password=False)),
        gemini_api_key="",
    )
    with TestClient(create_app(settings)) as http:
        yield http


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    paths = []

    def temporary(**kwargs):
        directory = TemporaryDirectory(dir=tmp_path, **kwargs)
        paths.append(Path(directory.name))
        return directory

    monkeypatch.setattr(etl, "TemporaryDirectory", temporary)
    yield paths
    assert all(not path.exists() for path in paths)


def register(client, kind="CSV", active=True, mapped=True):
    response = client.post(
        SOURCES,
        json={
            "name": f"Example {kind} {uuid4()}",
            "source_type": kind,
            "is_active": active,
            "description": "Synthetic billing",
        },
    )
    assert response.status_code == 201
    endpoint = f"{SOURCES}/{response.json()['id']}"
    if mapped:
        assert client.put(endpoint + "/mappings", json=MAPPINGS).status_code == 200
    return endpoint


def submit(client, endpoint, data, name="input.csv"):
    return client.post(endpoint + "/runs", files={"file": (name, data, "application/octet-stream")})


def test_registration_and_atomic_mapping_replacement(client):
    data = {"name": " Example ", "source_type": "JSON", "description": "Synthetic source"}
    response = client.post(SOURCES, json=data)
    assert response.status_code == 201 and response.json()["name"] == "Example"
    assert client.post(SOURCES, json=data).status_code == 409
    endpoint = SOURCES + "/" + response.json()["id"]
    assert client.get(endpoint).json() == response.json()
    url = endpoint + "/mappings"
    assert client.get(url).json() == []
    original = client.put(url, json=MAPPINGS)
    assert original.status_code == 200
    for bad in (
        [],
        MAPPINGS[:-1],
        [*MAPPINGS, {"source_field": "other", "target_field": "amount"}],
        [*MAPPINGS, {"source_field": "amt", "target_field": "currency"}],
        [*MAPPINGS, {"source_field": "ccy", "target_field": "currency", "default_value": "bad"}],
        [*MAPPINGS, {"source_field": "x", "target_field": "tax"}],
        [
            *MAPPINGS,
            {"source_field": "x", "target_field": "currency", "transformation": "private()"},
        ],
    ):
        rejected = client.put(url, json=bad)
        assert rejected.status_code == 422 and "private()" not in rejected.text
        assert client.get(url).json() == original.json()
    replacement = [
        *MAPPINGS,
        {
            "source_field": "ccy",
            "target_field": "currency",
            "default_value": "eur",
            "transformation": "UPPER",
        },
    ]
    updated = client.put(url, json=replacement)
    assert updated.status_code == 200 and client.get(url).json() == updated.json()
    assert (
        submit(client, endpoint, (SAMPLES / "invoices.json").read_bytes(), "bills.json").json()[
            "inserted_count"
        ]
        == 2
    )
    assert {item["currency"] for item in client.get(INVOICES).json()["items"]} == {"EUR"}


def test_mapping_writer_respects_processor_source_lock(client, engine):
    endpoint = register(client)
    key = UUID(endpoint.split("/")[-1])
    url = endpoint + "/mappings"
    original = client.get(url).json()
    update = [*MAPPINGS, {"source_field": "due", "target_field": "due_date"}]

    @event.listens_for(client.app.state.session_factory, "after_begin")
    def short_lock_timeout(session, transaction, connection):
        connection.exec_driver_sql("SET LOCAL lock_timeout = '150ms'")

    # Hold the same source lock as the Step 3 processor, in another connection.
    with Session(engine) as db, db.begin():
        db.get(DataSource, key, with_for_update={"read": True})
        assert client.put(url, json=update).status_code == 503
        assert client.get(url).json() == original
    assert client.put(url, json=update).status_code == 200
    assert len(client.get(url).json()) == 5


def test_failed_mapping_write_restores_previous_configuration(client):
    url = register(client) + "/mappings"
    original = client.get(url).json()
    engine = client.app.state.session_factory.kw["bind"]

    @event.listens_for(engine, "before_cursor_execute")
    def fail(conn, cursor, statement, params, context, many):
        if statement.startswith("INSERT INTO schema_mappings"):
            raise OperationalError(None, None, RuntimeError("private-db-marker"))

    response = client.put(url, json=MAPPINGS)
    assert response.status_code == 503 and "private-db-marker" not in response.text
    assert client.get(url).json() == original


@pytest.mark.parametrize(
    ("kind", "ext"),
    [("CSV", "csv"), ("EXCEL", "xlsx"), ("JSON", "json"), ("XML", "xml"), ("REST_API", None)],
)
def test_all_formats_source_to_history(client, engine, uploads, kind, ext):
    endpoint = register(client, kind)
    key = endpoint.split("/")[-1]
    if ext:
        response = submit(
            client, endpoint, (SAMPLES / f"invoices.{ext}").read_bytes(), f"test.{ext}"
        )
        assert len(uploads) == 1 and not uploads[0].exists()
    else:
        response = client.post(endpoint + "/runs", json={"alias": "sample-invoices"})
        assert not uploads
    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "SUCCEEDED" and run["inserted_count"] == run["received_count"] == 2
    assert run["source_id"] == key and run["source_type"] == kind
    assert run["started_at"] and run["finished_at"]
    assert client.get(RUNS + "/" + run["id"]).json() == run
    assert client.get(RUNS, params={"source_id": key, "status": "SUCCEEDED"}).json()["items"] == [
        run
    ]
    invoice_response = client.get(INVOICES, params={"source_id": key})
    items = invoice_response.json()["items"]
    assert {row["invoice_number"]: row["amount"] for row in items} == {
        "000123": "25000.50",
        "000124": "4.05",
    }
    assert "raw_payload" not in invoice_response.text
    with Session(engine) as db:
        stored = db.scalars(select(Invoice).order_by(Invoice.invoice_number)).all()
        assert len(stored) == 2 and stored[0].source_id == UUID(key)
        assert stored[0].raw_payload["amt"] == "25000.50"


def test_mixed_quality_and_idempotent_replay(client, engine):
    endpoint = register(client)
    content = synthetic_csv(100)
    first = submit(client, endpoint, content).json()
    assert (first["inserted_count"], first["duplicate_count"], first["rejected_count"]) == (
        90,
        4,
        6,
    )
    assert first["status"] == "PARTIAL_SUCCESS"
    with Session(engine) as db:
        before = [
            (r.id, r.updated_at, r.raw_payload)
            for r in db.scalars(select(Invoice).order_by(Invoice.id))
        ]
        assert len(before) == 90
        failed = db.scalars(select(FailedRecord)).all()
        assert len(failed) == 6 and all(row.raw_payload is None for row in failed)
        failed[0].raw_payload = {"hidden": "private-financial-marker"}
        db.commit()
    url = f"{RUNS}/{first['id']}/failed-records"
    result = client.get(url)
    assert "private-financial-marker" not in result.text and "raw_payload" not in result.text
    failures = result.json()["items"]
    assert [r["record_index"] for r in failures] == sorted(r["record_index"] for r in failures)
    assert all(row["row_number"] == row["record_index"] + 1 for row in failures)
    assert sorted(row["issues"][0]["code"] for row in failures) == [
        "amount_precision",
        "conflicting_duplicate",
        "conflicting_duplicate",
        "invalid_amount",
        "invalid_invoice_date",
        "missing_required_source",
    ]
    assert client.get(url, params={"offset": 2, "limit": 2}).json()["items"] == failures[2:4]
    second = submit(client, endpoint, content).json()
    assert first["id"] != second["id"]
    assert (second["inserted_count"], second["duplicate_count"], second["rejected_count"]) == (
        0,
        94,
        6,
    )
    for run in (first, second):
        assert run["received_count"] == sum(
            run[k + "_count"] for k in ("inserted", "duplicate", "rejected")
        )
    with Session(engine) as db:
        assert before == [
            (r.id, r.updated_at, r.raw_payload)
            for r in db.scalars(select(Invoice).order_by(Invoice.id))
        ]
        assert db.scalar(select(func.count()).select_from(PipelineRun)) == 2
    assert client.get(RUNS, params={"status": "PARTIAL_SUCCESS"}).json()["items"] == [second, first]


def test_pagination_filters_and_unknown_ids(client):
    key = register(client)
    other = register(client)
    for endpoint in (key, other):
        submit(client, endpoint, (SAMPLES / "invoices.csv").read_bytes())
    for url in (SOURCES, INVOICES, RUNS):
        results = client.get(url).json()["items"]
        assert len(results) >= 2
        assert client.get(url, params={"limit": 1}).json() == {
            "limit": 1,
            "offset": 0,
            "items": results[:1],
            "has_more": True,
        }
        assert client.get(url, params={"limit": 1, "offset": 1}).json()["items"] == results[1:2]
        for invalid in ({"limit": 0}, {"limit": 101}, {"offset": -1}, {"offset": 100001}):
            assert client.get(url, params=invalid).status_code == 422
    source_id = key.split("/")[-1]
    assert len(client.get(INVOICES, params={"source_id": source_id}).json()["items"]) == 2
    assert len(client.get(RUNS, params={"source_id": source_id}).json()["items"]) == 1
    assert client.get(RUNS + "?status=FAILED").json()["items"] == []
    for path in (SOURCES + "/bad", RUNS + "?status=private", INVOICES + "?source_id=bad"):
        assert client.get(path).status_code == 422
    missing = str(uuid4())
    for url in (
        SOURCES + "/" + missing,
        SOURCES + "/" + missing + "/mappings",
        RUNS + "/" + missing,
        RUNS + "/" + missing + "/failed-records",
    ):
        assert client.get(url).status_code == 404
    assert submit(client, SOURCES + "/" + missing, b"test").status_code == 404
    assert client.put(SOURCES + "/" + missing + "/mappings", json=MAPPINGS).status_code == 404


@pytest.mark.parametrize(
    ("kind", "name", "data"),
    [
        ("CSV", "bad.csv", b"a,b\n1"),
        ("JSON", "bad.json", b"[{"),
        ("XML", "bad.xml", b"<broken>"),
        ("EXCEL", "bad.xlsx", b"invalid workbook"),
    ],
)
def test_aborted_file_has_null_counts_and_safe_evidence(client, uploads, kind, name, data):
    result = submit(client, register(client, kind), data, name)
    assert result.status_code == 201 and name not in result.text
    run = result.json()
    assert run["status"] == "FAILED" and run["error_stage"] == "extraction"
    assert run["error_code"] in {"invalid_source_structure", "invalid_source_format"}
    assert all(
        run[field + "_count"] is None for field in ("received", "inserted", "duplicate", "rejected")
    )
    assert client.get(RUNS + "/" + run["id"]).json() == run
    assert not uploads[0].exists()


def test_all_rejected_is_distinct_from_configuration_abort(client):
    body = (SAMPLES / "business_invalid.csv").read_bytes()
    invalid = submit(client, register(client), body)
    assert invalid.status_code == 201 and invalid.json()["status"] == "FAILED"
    assert invalid.json()["rejected_count"] == 1 and invalid.json()["error_code"] is None
    aborted = submit(client, register(client, mapped=False), body)
    assert (
        aborted.json()["error_code"] == "missing_mapping"
        and aborted.json()["rejected_count"] is None
    )
    assert submit(client, register(client, active=False), body).status_code == 409


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (401, "external_api_authentication"),
        (429, "external_api_rate_limit"),
        (0, "external_api_timeout"),
    ],
)
def test_http_failures_are_recorded_without_secrets(client, monkeypatch, failure, code):
    endpoint = register(client, "REST_API")

    def handler(request):
        if not failure:
            raise httpx.ConnectTimeout("private-marker")
        return httpx.Response(failure, text="private-marker")

    options = etl.sample_options()
    options["transport"] = httpx.MockTransport(handler)
    monkeypatch.setattr(etl, "sample_options", lambda: options)
    response = client.post(endpoint + "/runs", json={"alias": "sample-invoices"})
    assert response.status_code == 201 and "private-marker" not in response.text
    assert response.json()["error_code"] == code and response.json()["status"] == "FAILED"


def test_reject_paths_urls_unsafe_aliases_and_transport_settings(client, monkeypatch, uploads):
    file = register(client)
    rest = register(client, "REST_API") + "/runs"
    for body in (
        {"path": "C:/private.csv"},
        {"url": "https://example.test"},
        {"alias": "https://name:private-marker@example.test"},
        {"alias": "not-configured"},
        {"alias": "../private-marker"},
        {"alias": "sample-invoices", "authorization": "private-marker"},
    ):
        result = client.post(rest, json=body)
        assert result.status_code == 422 and "private-marker" not in result.text
    assert (
        client.post(
            rest, json={"alias": "sample-invoices"}, headers={"Authorization": "private-marker"}
        ).status_code
        == 422
    )
    assert client.post(file + "/runs", json={"path": "C:/private.csv"}).status_code == 415
    assert submit(client, file, b"no", "../attack.csv").status_code == 422
    assert submit(client, file, b"no", "unknown.exe").status_code == 415
    assert submit(client, file, b"no", "wrong.xml").status_code == 415
    assert (
        client.post(
            file + "/runs", files={"file": ("wrong.csv", b"[]", "application/json")}
        ).status_code
        == 415
    )
    assert client.post(rest, files={"file": ("input.csv", b"hello")}).status_code == 415
    assert not uploads and not client.get(RUNS).json()["items"]
    options = {
        "endpoints": {etl.SAMPLE_ALIAS: APIEndpoint(url="https://localhost/unsafe")},
        "transport": httpx.MockTransport(lambda _: pytest.fail("Blocked URL reached transport")),
    }
    monkeypatch.setattr(etl, "sample_options", lambda: options)
    assert (
        client.post(rest, json={"alias": etl.SAMPLE_ALIAS}).json()["error_code"]
        == "external_api_error"
    )


def test_size_limit_without_content_length_and_extra_parts(client, uploads, monkeypatch):
    key = register(client)
    monkeypatch.setattr(etl, "MAX_FILE_BYTES", 32)
    assert submit(client, key, b"x" * 33).status_code == 413
    headers = {"Content-Type": "multipart/form-data; boundary=test"}

    def chunks():
        yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="x.csv"\r\n\r\n'
        yield b"x" * 17000
        yield b"\r\n--test--\r\n"

    assert client.post(key + "/runs", content=chunks(), headers=headers).status_code == 413
    assert (
        client.post(
            key + "/runs", files=[("file", ("a.csv", b"1")), ("file", ("b.csv", b"2"))]
        ).status_code
        == 400
    )
    assert (
        client.post(
            key + "/runs", files={"file": ("a.csv", b"1")}, data={"path": "private"}
        ).status_code
        == 400
    )
    assert not uploads
    assert not client.get(RUNS).json()["items"]


@pytest.mark.parametrize("table", ["invoices", "failed_records"])
def test_database_failure_rollback(client, engine, uploads, table):
    key = register(client)

    @event.listens_for(client.app.state.session_factory.kw["bind"], "before_cursor_execute")
    def interrupt(conn, cursor, statement, params, context, many):
        if statement.startswith(f"INSERT INTO {table}"):
            raise OperationalError(None, None, RuntimeError("private-marker"))

    response = submit(client, key, synthetic_csv(100))
    assert response.status_code == 503 and "private-marker" not in response.text
    run = response.json()
    assert run["status"] == "FAILED" and run["inserted_count"] is None
    assert run["error_code"] == "database_failure"
    assert client.get(RUNS + "/" + run["id"]).json() == run
    assert not uploads[0].exists()
    with Session(engine) as db:
        assert not db.scalar(select(Invoice.id)) and not db.scalar(select(FailedRecord.id))


def test_tracking_unavailable_and_capacity(client, uploads, monkeypatch):
    key = register(client)
    slots = client.app.state.execution_slots
    with slots, slots:
        assert submit(client, key, b"").status_code == 429
    marker = uuid4()

    def fail(*args, **kwargs):
        raise TrackingError(marker)

    monkeypatch.setattr(etl, "execute_pipeline", fail)
    response = submit(client, key, b"data")
    assert response.status_code == 503
    assert response.json() == {"detail": "tracking_failure", "run_id": str(marker)}
    assert len(uploads) == 1 and not uploads[0].exists()
