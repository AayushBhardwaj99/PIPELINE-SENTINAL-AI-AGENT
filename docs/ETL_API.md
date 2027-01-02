# Local financial ETL API

The ten operations below wrap the [existing runner](PIPELINE_RUNS.md). Use synthetic data on a loopback-only development stack. There is no login, tenant isolation or production authorization. A successful write against the regular service changes its PostgreSQL database.

## Quick start without development data

With the [development environment](../README.md#windows-powershell-development) installed and loopback PostgreSQL running, use a role allowed to create databases. From `backend` run the isolated demo.

```powershell
.\.venv\Scripts\python.exe -m scripts.demo_etl_api
```

It registers a CSV source, replaces mappings, uploads 100 fictional rows, reads the stored run, invoices and failures, then submits the same bytes again. Expect 90 inserts, four identical duplicates and six rejections initially. Replay inserts zero and skips 94. The script verifies 90 invoices directly through PostgreSQL and removes its disposable database.

For a running local installation see [Swagger UI](http://localhost:8000/docs). Rebuild the backend after adding multipart support. The API prefix is `http://127.0.0.1:8000/api/v1`.

## Operations

Paths are relative to `/api/v1`. IDs are UUIDs.

| Method | Path | Request and success response |
| --- | --- | --- |
| POST | `/data-sources` | Source object → 201, source with ID and timestamps |
| GET | `/data-sources` | 200, source page |
| GET | `/data-sources/{source_id}` | 200, source metadata |
| PUT | `/data-sources/{source_id}/mappings` | Complete JSON array → 200, validated mappings sorted by target |
| GET | `/data-sources/{source_id}/mappings` | 200, current array, empty before setup |
| POST | `/data-sources/{source_id}/runs` | Multipart file or alias JSON → 201, recorded run |
| GET | `/pipeline-runs` | 200, run page. Optional `source_id` and `status` |
| GET | `/pipeline-runs/{run_id}` | 200, run summary |
| GET | `/pipeline-runs/{run_id}/failed-records` | 200, rejection page with positions and issue lists |
| GET | `/invoices` | 200, canonical invoice page. Optional `source_id` |

Pages return `items`, `limit`, `offset` and `has_more`. The default limit is 25, with a range of 1–100. Offset is 0–100,000. Source and invoice pages use newest creation time first, run pages use latest start first, and UUIDs break ties in ascending order. Failure pages use ascending one-based record index. Request the next offset by adding the limit. Concurrent writes can shift pages. Mappings form a single bounded set of at most six entries.

## Reproducible requests

The following Python example runs inside the same disposable environment as the demo. Save or run it from `backend`. The client sends ordinary HTTP requests through FastAPI's in-process test transport. Neither the database password nor a financial URL goes into an API request.

```python
from pathlib import Path
from scripts.demo_etl_api import isolated_api

base = "/api/v1"
rules = [
    {"source_field": "bill_no", "target_field": "invoice_number", "is_required": True},
    {"source_field": "supplier", "target_field": "vendor_name", "transformation": "TRIM"},
    {"source_field": "issued_on", "target_field": "invoice_date"},
    {"source_field": "amt", "target_field": "amount"},
    {"source_field": "ccy", "target_field": "currency",
     "transformation": "UPPER", "default_value": "inr"},
]

with isolated_api() as (client, sessions):
    for kind in ("CSV", "REST_API"):
        created = client.post(f"{base}/data-sources", json={
            "name": f"Fictional billing {kind}", "source_type": kind,
            "description": "Synthetic example", "is_active": True,
        })
        created.raise_for_status()
        source_id = created.json()["id"]
        source = f"{base}/data-sources/{source_id}"
        client.put(f"{source}/mappings", json=rules).raise_for_status()
        if kind == "CSV":
            csv = Path("scripts/samples/processing.csv").read_bytes()
            response = client.post(f"{source}/runs", files={"file": ("bills.csv", csv, "text/csv")})
        else:
            response = client.post(f"{source}/runs", json={"alias": "sample-invoices"})
        response.raise_for_status()
        run = response.json()
        print(run["status"], run["inserted_count"], run["error_code"])
        detail = f"{base}/pipeline-runs/{run['id']}"
        print(client.get(detail).json())
        print(client.get(f"{detail}/failed-records", params={"limit": 5}).json())
        print(client.get(f"{base}/invoices", params={"source_id": source_id}).json())
```

The mixed CSV produces a partial success. Its first occurrence of `000123` inserts with amount `"25000.50"`. The REST sample succeeds with two invoices in its own source. For a failed-only history query use `GET /api/v1/pipeline-runs?status=FAILED&limit=10&offset=0`.

An illustrative run response with example identifiers and timestamps follows.

```json
{
  "id": "3d2c2235-5842-4c0d-aede-41949a76e957",
  "source_id": "e8018814-ec9c-4fec-80c8-382914939afb",
  "source_type": "CSV",
  "status": "PARTIAL_SUCCESS",
  "started_at": "2026-01-15T10:00:00Z",
  "finished_at": "2026-01-15T10:00:01Z",
  "received_count": 6,
  "inserted_count": 1,
  "duplicate_count": 1,
  "rejected_count": 4,
  "error_stage": null,
  "error_code": null
}
```

A failure item includes `record_index`, nullable `row_number` and `worksheet`, and `issues`. Each issue includes stage, code, message and relevant source and target names. The same record can have multiple issues. Invoice amounts serialize as strings. Both read projections omit raw payloads even if an earlier trusted runner retained them.

## Registration and mapping policy

Source names are trimmed, unique, nonblank and up to 150 characters. Description is optional up to 1,000 characters. Active defaults to true. Types are `CSV`, `EXCEL`, `JSON`, `XML` and `REST_API`. There is no deletion or credential-management operation. Treat source names, descriptions, labels and mapping defaults as visible metadata. Never store secrets there.

PUT replaces the complete set. Every configuration must map invoice number, vendor, issue date and amount. Due date and currency are optional. Use one exact source label per unique target. Optional text defaults apply only to absent keys. Rules are limited to `TRIM`, `UPPER` and `LOWER`. HTTP uses ISO dates and the [existing validation rules](FINANCIAL_PROCESSING.md). Unknown properties and invalid defaults fail before replacement. Validation and replacement occur in one database transaction. A source row lock serializes writers against processing. A run sees the configuration committed when processing takes its shared lock, which can be later than upload start.

## Input boundary

- Use JSON for source and mapping writes and for REST execution. The JSON body cap is 16 KiB. No client-supplied execution options, query parameters on writes, authorization headers or raw-retention switches are accepted.
- File runs require one `file` part with a simple filename ending in `.csv`, `.xlsx`, `.json` or `.xml` matching the source. Use the corresponding media type. Missing or generic `application/octet-stream` is accepted. Text formats also allow `text/plain`. The selected reader validates actual contents. A declared type alone cannot prove file format.
- The server counts bytes as they arrive. The file cap is 10 MiB, with up to 16 KiB additional space in the multipart request budget. Extra files, text fields, path-like names and incomplete requests are rejected. Starlette manages the upload spool. The runner reads a generated file in a private temporary directory which is removed after processing. The caller never chooses a local filesystem path.
- CSV uses a comma. Excel uses the first worksheet and row 1 for headers. JSON expects a top-level array. XML uses direct `invoice` children. Existing [limits and parser restrictions](EXTRACTION.md#development-limits) apply, including the 10,000-record limit. No macros or formulas execute.
- The sole REST alias `sample-invoices` is bound in backend code to an in-process HTTPX mock serving `scripts/samples/api_response.json`. It uses the real REST extractor and `data.invoices` parser. No live upstream is enabled over HTTP. The trusted Python reader keeps its destination, redirect, TLS and size checks.
- Two execution requests can occupy a process concurrently, including body reading. Calls are synchronous from the client's perspective. A disconnect after the operation starts does not prove rollback. Inspect history before resubmitting.

## HTTP and run outcomes

| HTTP | Meaning |
| --- | --- |
| 200 | Successful read or replacement |
| 201 | Source created or an execution attempt recorded. Always inspect the run status. |
| 400 / 413 / 415 | Malformed multipart or length, body too large, or incompatible format |
| 403 | Development guard, host or origin rejected |
| 404 / 409 | Missing resource, or duplicate source name or inactive source |
| 422 | Invalid UUID, filter, JSON, mapping, alias or unsupported write parameter |
| 429 | Both local execution slots are in use |
| 503 | Database, unexpected execution, file-read or tracking failure. May contain a recorded run, or a safe error such as `{"detail":"tracking_failure","run_id":"…"}`. |
| 500 | Unexpected application error with generic detail |

`RUNNING` is visible during work. A completed `SUCCEEDED` or `PARTIAL_SUCCESS` run, or a `FAILED` run where every row was rejected, has counts that reconcile. An aborted attempt has null counts and a stage and code. For example, a malformed JSON file can produce HTTP 201 and `FAILED` with `invalid_source_format`. A mock upstream 429 becomes a recorded `external_api_rate_limit` failure, distinct from local admission throttling. See [transaction semantics](PIPELINE_RUNS.md#transactions-and-recovery-limits).

## Development boundaries

Compose publishes to loopback. ETL routes check local hostnames, write origins and development mode. They are disabled under `APP_ENV=production`. These checks do not authenticate clients. Avoid public binding and proxies. Use synthetic data only. No live REST credential registry, job queue, retries, stale-run repair, incident detection or AI functionality is provided.

Phase 3 can read `pipeline_runs` for outcomes and use the run ID to find `failed_records`. A failed extraction may have no individual records. A partial run can provide several record positions and codes for investigation. No monitoring state changes occur when these endpoints are read.
