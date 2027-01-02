# Tracked invoice runs

A run is one attempt to read and process a registered source. The same file can produce two run IDs and only one set of invoices. The run ID answers “what happened on this attempt?” The source and invoice number still decide whether an invoice already exists.

## Try it locally

Use the [backend development setup](../README.md#windows-powershell-development) with local PostgreSQL and a role allowed to create databases. From `backend` run the isolated demo.

```powershell
.\.venv\Scripts\python.exe -m scripts.demo_pipeline
```

The [demo](../backend/scripts/demo_pipeline.py) uses the Step 3 loopback-only disposable database helper. It migrates a fresh database, registers a synthetic CSV source, installs explicit mappings, verifies four runs and removes the database. An interrupted process can leave a disposable database behind.

| Input | Status | Inserted | Duplicates | Rejected |
| --- | --- | ---: | ---: | ---: |
| `processing.csv` | PARTIAL_SUCCESS | 1 | 1 | 4 |
| Same input | PARTIAL_SUCCESS | 0 | 2 | 4 |
| `missing_columns.csv` | FAILED | — | — | — |
| `invoices.csv` | SUCCEEDED | 1 | 1 | 0 |

The third attempt cannot extract a reliable collection, so counts are unknown. The fourth contains one identical invoice and one new invoice. The demo leaves two invoices, four runs and eight rejection rows in its isolated database before cleanup.

## Call the runner

The [Step 5 ETL API](ETL_API.md) offers a narrower local interface. Its HTTP 201 response means an attempt was recorded. Inspect the status, nullable counts and error code to determine the business outcome. The Python options below remain server-owned.

Apply [migration 0003](../README.md#financial-tables-and-migration) and register the source and [mappings](FINANCIAL_PROCESSING.md#configure-fields-explicitly) first. Pass your synchronous SQLAlchemy session factory, a registered UUID and a **trusted** backend input. This call writes to the configured database.

```python
from app.models import RunStatus
from app.pipelines.runner import execute_pipeline

def import_csv(source_id, trusted_path, session_factory):
    run = execute_pipeline(
        source_id,
        trusted_path,
        session_factory,
        extractor_options={"delimiter": ","},
    )
    if run.status == RunStatus.FAILED:
        print(run.id, run.error_code or "all_records_rejected")
    return run
```

The registered source type selects a Step 2 reader. Pass a server-selected path for CSV, XLSX, JSON or XML. For REST use a configured alias and supply the backend-owned `endpoints` mapping through `extractor_options`. All [extraction restrictions](EXTRACTION.md#http-policy) still apply. Never forward user-controlled paths, endpoint configurations or arbitrary reader options. The optional `date_format` follows the [Step 3 policy](FINANCIAL_PROCESSING.md#canonical-values).

An unknown source raises `ConfigurationError` without creating an orphan row. Inactive registered sources produce a failed attempt before extraction. Mapping validation and source revalidation occur in the invoice transaction.

## Interpret the summary

`RunSummary` includes the UUID `id`, `source_id`, source type, status, database timestamps, counts and optional error stage and code. `duration_ms` is a property computed from timestamps. The summary omits input paths, transport configuration and financial payloads.

| Durable state | Interpretation |
| --- | --- |
| `RUNNING` | The attempt started. Finish time and counts are null. |
| `SUCCEEDED` | No rejections. Empty inputs and duplicate-only replays qualify. |
| `PARTIAL_SUCCESS` | At least one rejection and at least one insertion or identical duplicate. |
| `FAILED` with counts | All records were rejected. Each has an issue list. |
| `FAILED` without counts | The attempt aborted. Inspect `error_stage` and `error_code`. |

For completed processing, `received_count = inserted_count + duplicate_count + rejected_count`. A conflict is a rejection. Identical duplicates produce no failure row. Typical abort codes include `inactive_source`, `invalid_source_structure`, `missing_mapping` and `database_failure`. Unclassified exceptions use `unexpected_failure`. Check the returned status even when the call returns normally.

## Inspect a rejection

The database associates a single `failed_records` row with each rejected index in a run. It contains the one-based index, physical row and worksheet where available, and a JSONB array of issues. Each issue carries a stage, code, safe message and relevant source and target names. To inspect the first 50 positions from a known run without fetching raw data, use a bounded projection.

```python
from sqlalchemy import select
from app.models import FailedRecord

def rejection_positions(session, run_id):
    return session.execute(
        select(FailedRecord.record_index, FailedRecord.row_number, FailedRecord.issues)
        .where(FailedRecord.run_id == run_id)
        .order_by(FailedRecord.record_index)
        .limit(50)
    ).all()
```

Rejected payload storage defaults to SQL NULL. Only set `retain_failed_payloads=True` for data you are authorized to retain. That option persists the full original structured object, including unmapped fields. A payload flagged `invalid_raw_payload` is always omitted. Accepted invoices retain their original JSONB under the Step 3 policy. Even worksheet and source field names can be sensitive. Restrict database access and define retention before handling private data. No automatic purge is implemented.

## Transactions and recovery limits

1. Commit `RUNNING` so another session can observe the attempt. Release the session before reading a file or waiting on HTTP.
2. Lock the run in a fresh transaction. Stage invoices under the existing [duplicate policy](FINANCIAL_PROCESSING.md#identity-conflicts-and-transactions). Write rejection rows in groups of 250. Save final counts, state and completion time together. Return only after commit.
3. On failure, close the transaction and reread the attempt under lock in another transaction. Preserve an already committed result if acknowledgement was lost. Otherwise, mark the running attempt failed with a sanitized stage and code. No provisional counts survive.

If the service cannot confirm the durable state, `TrackingError.run_id` identifies the attempt to reconcile. A process crash can leave `RUNNING` behind. Check its state before replay. No automatic retry or stale-run repair is provided. The standalone `process_batch` entry point still works independently and creates no run history.

The migration uses restricted foreign keys and a unique run-position pair. Downgrading to `0002_financial_etl_foundation` drops both tracking tables and their contents. Verify rollback only in disposable databases. Phase 3 can read terminal attempts and join issues by run ID. Monitoring, incident creation, scheduling and AI investigation remain future work.

## Run the tests

From `backend` in a fresh PowerShell session with local test database creation rights, run the following. Tests isolate database changes and mock REST traffic and Gemini.

```powershell
$env:TEST_POSTGRES_URL = 'local'
$env:DATABASE_HOST_OVERRIDE = '127.0.0.1'
.\.venv\Scripts\python.exe -m pytest tests/integration/test_pipeline_runs.py -q
.\.venv\Scripts\python.exe -m pytest -q
```
