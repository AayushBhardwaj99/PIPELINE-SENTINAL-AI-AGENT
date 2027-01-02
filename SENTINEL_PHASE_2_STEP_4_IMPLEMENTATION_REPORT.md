# Pipeline Sentinel · Phase 2, Step 4 implementation report

## Scope and starting point

The repository was clean on `main` at `468c546`, in sync with `origin/main`. The [roadmap](docs/PROJECT_ROADMAP.md) and [Step 3 handoff](SENTINEL_PHASE_2_STEP_3_IMPLEMENTATION_REPORT.md#26-readiness-for-step-4) identified execution tracking and persistent record failures as the next work. The implementation adds a synchronous Python runner and two PostgreSQL tables. Existing standalone extraction and processing callers remain supported.

A run represents an attempt. If the same invoice file is processed twice, the system records two attempts while retaining each unique invoice once.

## Implementation

| Area | Changes |
| --- | --- |
| Storage | [ORM models](backend/app/models/pipeline_run.py), [model exports](backend/app/models/__init__.py) and [migration 0003](backend/migrations/versions/0003_pipeline_runs.py) |
| Execution | [Runner](backend/app/pipelines/runner.py) and shared [transaction-aware processing](backend/app/pipelines/processing/service.py) |
| Verification | [Run tests](backend/tests/integration/test_pipeline_runs.py) and [historical migration test](backend/tests/integration/test_financial_etl.py) |
| Demo | [Four tracked attempts](backend/scripts/demo_pipeline.py) reuse the isolated database and synthetic source setup from [Step 3](backend/scripts/demo_processing.py) |
| Documentation | [README](README.md), [architecture](docs/ARCHITECTURE.md), [processing](docs/FINANCIAL_PROCESSING.md), [run guide](docs/PIPELINE_RUNS.md), roadmap and this report |

No new dependencies, changes to applied revisions, API routes or frontend changes were required.

## Data and transaction decisions

- `pipeline_runs` stores the attempt UUID, registered source and type, timestamps, status and either reconciled counts or a safe abort stage and code. PostgreSQL enforces valid combinations. An index supports source history by start time.
- `failed_records` stores one row per rejected run position, including optional worksheet and row, plus all structured issues. Foreign keys restrict deletion. Original rejected payload storage requires explicit opt-in. Invalid raw payloads are omitted even with opt-in. No file paths, transport settings or exception text are included in run summaries.
- `execute_pipeline` commits `RUNNING` before extraction, releases the session for I/O, then stages invoices, rejection chunks and the final summary in one transaction. `process_batch` continues to manage its own transaction for standalone use.
- A batch with zero rejections succeeds, including empty and duplicate-only inputs. Mixed outcomes produce `PARTIAL_SUCCESS`. An all-rejected batch produces `FAILED` with actual counts. An aborted attempt produces `FAILED` with null counts and an error code. An unknown source cannot own a run and raises a configuration error.
- After rollback, a separate transaction reads the run under lock. It preserves an already committed terminal state if acknowledgement failed. A tracking outage raises `TrackingError` with the attempt ID. No automatic replay occurs.

The first demo exposed an intermediate ORM flush before the finish timestamp was set. The runner now writes rejection chunks before changing the status, counts and finish time together. Regression tests cover rollback during the second evidence chunk and failures just before and after commit.

## Verification results

| Check | Observed result |
| --- | --- |
| Dependency compatibility | All 76 installed packages compatible |
| Ruff lint and format | Passed, 60 files already formatted |
| Focused Step 4 PostgreSQL suite | 19 passed |
| Full backend suite | **332 passed in 22.13 seconds**, including the 313 previous tests |
| Tracked demo | Four runs, eight rejected positions, two invoices |
| Existing standalone demo | One invoice after two passes |
| Local HTTP checks | Six HTTP 200 responses. The four OpenAPI application routes are unchanged |
| Schema | `0003_pipeline_runs` current and sole head. Alembic detected no drift |

Coverage includes the five source readers, mocked HTTP authentication failure, duplicate-only replay, two concurrent tracked writers, multiple issues per rejected position, retention policy, redaction, database state constraints and migration reversibility. The historical migration test still exercises the original 0001→0002 boundary before advancing to current head for the metadata comparison.

The tracked demo returned the following results.

| Attempt | Status | Inserted | Duplicates | Rejected | Abort code |
| --- | --- | ---: | ---: | ---: | --- |
| Mixed CSV | PARTIAL_SUCCESS | 1 | 1 | 4 | — |
| Replay | PARTIAL_SUCCESS | 0 | 2 | 4 | — |
| Malformed CSV | FAILED | — | — | — | `invalid_source_structure` |
| Clean CSV | SUCCEEDED | 1 | 1 | 0 | — |

## Database preservation and security

Tests and demos used randomly named disposable databases on loopback PostgreSQL. Rollback from 0003 to 0002 preserved existing source, invoice and mapping data in the test database. The forward migration was applied to the existing local Compose database after testing. Its OID remained 16384. The counts for `data_sources`, `schema_mappings` and `invoices` were zero before and after. Both development tracking tables were empty, and no matching test or demo databases remained. No volume was replaced.

The health checks reported a connected database and Gemini connectivity `not_checked`. Tests used mocks and synthetic data. The status checks and demos made no real model or financial API calls. The private environment file remains ignored. The pre-push review includes configured secret and common credential pattern checks against the changes and available Compose logs.

## Reproduce

Use the existing local development setup. From `backend` in a fresh PowerShell session with a local test-capable role, run the following.

```powershell
$env:DATABASE_HOST_OVERRIDE = '127.0.0.1'
$env:TEST_POSTGRES_URL = 'local'
uv pip check
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\python.exe -m pytest tests/integration/test_pipeline_runs.py -q
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe -m scripts.demo_pipeline
.\.venv\Scripts\python.exe -m scripts.demo_processing
```

From the project root, with the Compose backend running, verify the local installation.

```powershell
docker compose exec -T backend alembic upgrade 0003_pipeline_runs
docker compose exec -T backend alembic current
docker compose exec -T backend alembic heads
docker compose exec -T backend alembic check
foreach ($route in '/', '/api/v1/health/live', '/api/v1/health/ready', '/api/v1/system/status', '/docs', '/openapi.json') {
    (Invoke-WebRequest -UseBasicParsing -Uri ("http://127.0.0.1:8000" + $route)).StatusCode
}
git diff --check
git check-ignore -v .env
```

## Remaining limits

A crash can leave a visible `RUNNING` row. Manual reconciliation may be necessary when the database is unavailable. Retention, authorization and redaction policies are needed before storing private data. Downgrading 0003 deletes tracking history. Monitoring, incident detection, automated retries, scheduling, public execution endpoints and AI investigation remain outside Step 4.
