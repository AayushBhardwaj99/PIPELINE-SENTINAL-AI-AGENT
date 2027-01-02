# Pipeline Sentinel · Phase 2, Step 5 implementation report

## Result and starting point

**Phase 2 passed local development acceptance.** The working tree was initially clean on `main` at `cce159e`. Steps 1–4 provided five existing PostgreSQL tables, five readers, exact invoice processing and the transaction-owning `execute_pipeline` runner. The API exposed the system checks. Step 5 added ten financial operations without adding a table or changing a migration. No Phase 3 functionality, commit or push is included.

## Change inventory

| Action | Files |
| --- | --- |
| Added HTTP layer | [Endpoints](backend/app/api/v1/endpoints/etl.py), [request controls](backend/app/api/v1/etl_requests.py), [Pydantic schemas](backend/app/schemas/etl.py), [application service](backend/app/services/etl.py) |
| Updated backend | [Router](backend/app/api/v1/router.py), [app factory](backend/app/main.py), [runner](backend/app/pipelines/runner.py), `backend/pyproject.toml`, `backend/requirements.txt` and `backend/requirements-dev.txt` |
| Added verification tools | [Generator](backend/scripts/synthetic_invoices.py), [demo](backend/scripts/demo_etl_api.py), [benchmark](backend/scripts/benchmark_etl.py) |
| Added tests | [Unit](backend/tests/unit/test_etl_requests.py) and [PostgreSQL integration](backend/tests/integration/test_etl_api.py) |
| Updated guides | [README](README.md), [architecture](docs/ARCHITECTURE.md), [roadmap](docs/PROJECT_ROADMAP.md), [extraction](docs/EXTRACTION.md), [processing](docs/FINANCIAL_PROCESSING.md) and [runs](docs/PIPELINE_RUNS.md) |
| Added documentation | [ETL API](docs/ETL_API.md), this report and the [consolidated report](SENTINEL_PHASE_2_FINAL_IMPLEMENTATION_REPORT.md) |

The existing universal uv workflow added only `python-multipart==0.0.37` to both locks, within `>=0.0.22,<1`. The host environment synced successfully. Only the backend Compose service was rebuilt. No existing tests were edited.

## API and transaction behavior

All paths use `/api/v1`. The [usage guide](docs/ETL_API.md#reproducible-requests) includes a tested Python example and response shape.

| Resource | Operations |
| --- | --- |
| `/data-sources` and `/data-sources/{source_id}` | POST and GET collection, GET detail |
| `/data-sources/{source_id}/mappings` | PUT complete mapping set and GET current configuration |
| `/data-sources/{source_id}/runs` | POST one file or the server-owned sample alias |
| `/pipeline-runs` and `/pipeline-runs/{run_id}` | GET filtered history and GET detail |
| `/pipeline-runs/{run_id}/failed-records` | GET rejected positions and issues |
| `/invoices` | GET canonical invoices with decimal strings |

For example, POST `{"name":"Fictional billing","source_type":"CSV"}` to the source collection. The 201 response includes the source UUID. PUT the complete mapping array from the guide, then POST a `file` part named `bills.csv`. For a mapped REST source the request body is `{"alias":"sample-invoices"}`. The demo's first upload returned this subset of the 201 response.

```json
{"status":"PARTIAL_SUCCESS","received_count":100,"inserted_count":90,"duplicate_count":4,"rejected_count":6}
```

Mapping replacement locks the source and validates the entire set with the existing rule validator. An invalid set or failed insert leaves the previous set intact. A separate PostgreSQL session holding the processor's shared source lock blocked an edit until release. The processor reads the set committed when its shared lock is acquired. An edit during extraction can therefore affect that attempt.

The runner checks source type again to prevent an alias and a local path from being interchanged during a registration change. HTTP never commits staged invoices itself. Invoice and evidence writes and final counts still commit together. Rejected uploads before execution receive a client error. A recorded attempt can return 201 with financial rejections or an extraction abort. An infrastructure failure returns 503, with a safe run summary when available. A tracking failure gives a reconciliation UUID. Null aborted counts are preserved.

## Tests and verification

| Executed check | Observed result |
| --- | --- |
| `uv pip check` and container `pip check` | 77 compatible local packages and no broken container requirements. pip disabled its unwritable container cache. |
| Ruff lint and formatting | Passed, 69 files formatted |
| New HTTP tests | 37 passed, comprising 14 unit and 23 integration cases |
| Previous unit tests | 265 passed |
| All PostgreSQL integration tests | 90 passed, including the 23 new cases |
| Full backend suite | **369 passed in 33.51 seconds**, no failures or skips |
| Five-format HTTP ingestion | CSV, XLSX, JSON, XML and in-process REST each returned two invoices with `000123` and `000124` and amounts `"25000.50"` and `"4.05"` |
| Rollback | Injected invoice and rejection insert failures yielded 503, null counts and no partial business or rejection rows |
| Execution and rejection history | Filtered and paged reads matched stored runs. A deliberately retained raw marker was absent from the failed-record response. |
| Temporary storage | Successful, aborted, interrupted and oversized uploads covered. Spool closure checked on truncation and overflow. Zero leftover `sentinel-upload-` directories after verification. |
| Docker Compose | Configuration valid. Backend and PostgreSQL healthy. Frontend running. |
| Local HTTP | Root, liveness, readiness, system status, Swagger and OpenAPI all returned 200. Live source, run and invoice collections returned empty 200 pages. |
| Frontend | ESLint, Prettier check, TypeScript and Vite build passed. In the browser, Refresh advanced the timestamp and retained connected backend and database indicators. Gemini remained unconfigured. |
| Schema | `0003_pipeline_runs` current and sole head. Alembic found no upgrade operations. |
| Database preservation | `sentinel_db` OID 16384 before and after, all five development tables at zero rows both times. No matching disposable databases remained. |

The full suite includes the focused groups. The original 332 tests remained active. A separate run of the guide's exact example confirmed partial CSV success with one insertion and REST success with two insertions.

## Synthetic quality and replay

Seed 20260115 generates shuffled blocks of 100 with 90 fresh, zero-padded IDs, four exact repetitions, two conflicting versions of a new identity, and one each of a blank required supplier, impossible date, negative amount and excess precision. A partial final block contains clean rows. Sizes from 1 to 10,000 are supported. Expected counts are computed from block composition independently of API results.

The 100-row demo saw 90 inserts, four skips and six rejections. A separate replay attempt saw zero inserts, 94 skips and six rejections. The six codes included two `conflicting_duplicate` results plus `missing_required_source`, `invalid_invoice_date`, `invalid_amount` and `amount_precision`. Direct SQL checks found 90 invoices after replay. The integration test compared IDs, update timestamps and raw payloads before and after. Every completed sample reconciled its counts.

## Development benchmark

| Rows | Inserted | Duplicates | Rejected | Extract ms | Process and load ms | HTTP ms | Rows/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 90 | 4 | 6 | 2.64 | 48.36 | 69.52 | 1,438.4 |
| 1,000 | 900 | 40 | 60 | 4.58 | 314.71 | 368.00 | 2,717.4 |
| 5,000 | 4,500 | 200 | 300 | 17.45 | 1,918.95 | 1,865.07 | 2,680.9 |

These are medians of three repetitions per size on the final implementation. The benchmark used an Intel Core i5-12500H with 16 logical processors and 15.7 GiB of physical RAM, Windows 11 build 26300, Python 3.12.4 and PostgreSQL 17.12 in Docker Desktop. No CPU or memory allocation to Docker was assumed.

A newly migrated disposable database started empty. Each measurement used a new source with no matching invoices. Earlier sources stayed in the database until cleanup. The standalone component timings came from a separate execution on another fresh source. The HTTP timer covered the in-process TestClient multipart request through response decoding, including the tracked transaction. Setup, dataset generation, subsequent SQL verification and network transit were outside this timer. Component medians cannot be added to predict HTTP time. Throughput divides input rows by median HTTP seconds.

An earlier development pass gave HTTP medians of 63.97, 251.93 and 1,326.64 ms respectively. Variation between local runs is material. No production capacity or performance improvement is inferred. Both passes verified stored invoice counts for both execution paths at each repetition.

## Security and limits

The application checks development mode, local hostnames, write origins and typed requests. File uploads enforce actual streamed bytes, multipart headers, file size and a single matching part. Temporary paths are generated on the server. REST accepts a single alias backed by HTTPX MockTransport. Tests rejected client paths, embedded URL credentials, arbitrary destinations and authorization overrides. The SSRF guard also rejected an unsafe mocked backend destination. Errors omit submitted values and driver messages. History projections omit raw payloads. The private environment is ignored. The final review covers the Git diff, new files and available Compose logs for configured secrets and common credential signatures.

Two synchronous executions per process are permitted. Collection size is bounded to 100. There is no authentication, distributed concurrency control, job scheduler, automatic retry or live upstream registry. The application must remain local and synthetic. Metadata, canonical invoices and issue labels remain visible to local callers. No test or demo called a real financial service or Gemini.

## Reproduction

Use the existing local development database role with permission to create disposable databases. Start from the repository root in a fresh PowerShell session.

```powershell
docker compose config --quiet
docker compose up -d --no-deps --build --wait backend
docker compose exec -T backend python -m pip check
docker compose exec -T backend alembic current
docker compose exec -T backend alembic heads
docker compose exec -T backend alembic check
Set-Location backend
uv pip sync requirements-dev.txt
uv pip check
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
$env:DATABASE_HOST_OVERRIDE = '127.0.0.1'
$env:TEST_POSTGRES_URL = 'local'
.\.venv\Scripts\python.exe -m pytest tests/unit/test_etl_requests.py tests/integration/test_etl_api.py -q
.\.venv\Scripts\python.exe -m pytest tests/unit --ignore=tests/unit/test_etl_requests.py -q
.\.venv\Scripts\python.exe -m pytest tests/integration -q
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.demo_etl_api
.\.venv\Scripts\python.exe -m scripts.benchmark_etl --sizes 100 1000 5000 --repeats 3 --seed 20260115
Set-Location ../frontend
npm.cmd run lint
npm.cmd run format:check
npm.cmd run build
Set-Location ..
git diff --check
git status -sb --untracked-files=all
```

Open [system status](http://localhost:5173/) and click Refresh. The database and API should remain connected. The user-facing page makes no Gemini request.

## Acceptance checklist

- [x] Controlled HTTP operations reuse the existing five readers, mappings, exact validation and transactional runner.
- [x] Replays, conflicts, mixed data, null counts, mapping locks, rollback and all five input formats verified against PostgreSQL.
- [x] No existing test weakened. All 369 tests passed.
- [x] Demo, deterministic dataset, local benchmark, API guide and final Phase 2 report supplied.
- [x] Original schema, development data and frontend behavior preserved.
- [x] No real Gemini calls, incidents, agents, monitoring workers or other Phase 3 work.

**Final disposition**

Phase 2 is complete for the documented development scope.

## Final review after resuming

The review found no matches for configured secrets or the checked credential patterns across 24 changed and new files and 2,838 Compose log lines. Both .env paths were ignored. All 86 local documentation links and the whitespace checks passed. After Docker Desktop restarted, the existing containers started without recreation. PostgreSQL confirmed zero rows across all five application tables and revision 0003_pipeline_runs.
