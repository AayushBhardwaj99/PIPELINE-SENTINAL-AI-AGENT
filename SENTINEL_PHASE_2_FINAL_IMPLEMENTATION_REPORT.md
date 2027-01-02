# Pipeline Sentinel · Phase 2 final implementation report

## 1. Executive summary

**Phase 2 is complete for local development with synthetic financial records.** Ten FastAPI operations connect source registration and explicit mappings to five readers, deterministic invoice processing, transactional PostgreSQL loading, tracked attempts and bounded history. The final backend suite passed all 369 tests. The original status page still refreshes successfully. The application remains unauthenticated and local.

The original reports provide the implementation history for [storage](SENTINEL_PHASE_2_STEP_1_IMPLEMENTATION_REPORT.md), [extraction](SENTINEL_PHASE_2_STEP_2_IMPLEMENTATION_REPORT.md), [processing](SENTINEL_PHASE_2_STEP_3_IMPLEMENTATION_REPORT.md), [tracking](SENTINEL_PHASE_2_STEP_4_IMPLEMENTATION_REPORT.md) and [HTTP integration and final verification](SENTINEL_PHASE_2_STEP_5_IMPLEMENTATION_REPORT.md).

## 2. Financial ETL architecture

```text
FastAPI → validated metadata and mapping operations → PostgreSQL
        → bounded file or offline alias → execute_pipeline
             → record RUNNING
             → extract one source outside a database transaction
             → stage mapped and validated invoice decisions
             → commit invoices + failed positions + final counts
        → safe projections of registered sources, runs, issues and invoices
```

**One invoice, from file to table.** Imagine a row with `bill_no` equal to `000123`, supplier `Fablefinch, Ltd`, amount `25000.50` and date `2026-01-15`. The client uploads the file for its registered CSV source. The backend creates a private temporary file and starts a run. The CSV reader keeps each field as text, including the leading zeros. A mapping says that `bill_no` is our `invoice_number`. Another can trim the supplier's surrounding spaces. The validator turns the date into a calendar date and checks that the amount is exactly representable in cents. PostgreSQL stores the new invoice and its original structured fields. A replay with the same business values skips the invoice. A different amount under the same identity produces a rejection with a position and reason. The temporary file is removed when handling finishes.

## 3. Final repository structure

| Path | Responsibility |
| --- | --- |
| `backend/app/api/v1` and `app/schemas` | System and ETL routes, request guards, typed responses |
| `backend/app/services/etl.py` | Registration, mapping replacement, server-owned upload paths and sample alias |
| `backend/app/pipelines/extraction` | Readers, registry, bounded records, limits and errors |
| `backend/app/pipelines/processing` | Pure mapping and validation, PostgreSQL loading and standalone batch processing |
| `backend/app/pipelines/runner.py` | Tracked orchestration of one synchronous attempt |
| `backend/app/models`, `app/db` and `backend/migrations` | Typed ORM, sessions, constraints and schema history |
| `backend/scripts` and `scripts/samples` | Synthetic data, demos and reproducible benchmark |
| `backend/tests/unit` and `backend/tests/integration` | Offline tests and isolated PostgreSQL checks |
| `frontend` and `docs` | Existing status application and developer guides |

## 4. Final database schema

| Table | Principal data and constraints |
| --- | --- |
| `data_sources` | UUID, unique nonblank name, type, optional description, active flag and timestamps |
| `schema_mappings` | UUID and source FK, exact source label, target, rule, required flag and optional text default. Unique source and label pair |
| `invoices` | UUID and source FK, invoice number, vendor, issue date, optional due date, exact amount, currency, original JSONB object and timestamps. Unique source and invoice number |
| `pipeline_runs` | UUID, source FK and type snapshot, start and finish times, state, counts or abort stage and code. Checks enforce state and count consistency |
| `failed_records` | UUID, run FK, one-based position, optional row and worksheet, nonempty JSONB issue array and optional raw object. One row per run and record index |

Parent deletion is restricted. The schema advances from `0001_data_sources` to `0002_financial_etl_foundation` to `0003_pipeline_runs`. Alembic identified that last revision as the sole current head and found no drift. Step 5 required no schema changes.

## 5. Supported data source formats

| Source | Local API input |
| --- | --- |
| CSV | UTF-8, optional BOM, comma-separated, strict header and row width |
| EXCEL | Plain XLSX, first worksheet, first row as headers. Formula and error cells rejected |
| JSON | Array of objects. Duplicate keys and nonfinite numbers rejected |
| XML | Restricted root, direct invoice elements and flat fields. DTD and external entity resolution blocked |
| REST_API | `sample-invoices` alias backed by an HTTPX mock. A single JSON page with `data.invoices` |

Trusted Python callers have additional reader options. The HTTP interface exposes a deliberately small set. All five input paths were verified from registration to persisted values.

## 6. Extraction design

The factory maps the existing source enum to a reader. Readers produce the same `ExtractionResult` containing ordered records, timing, safe source identifier, metadata and warnings. Each record has a one-based index and available physical position. JSON fractions retain original token text. XLSX decimal tokens preserve available precision. Bytes, original file layout and formatting already lost to a producer cannot be reconstructed. Malformed sources abort extraction. Read the [extraction contract](docs/EXTRACTION.md) for parser limits.

## 7. Schema mapping design

Mappings are explicit, case-sensitive and source-specific. Invoice number, vendor, date and amount need configured targets. Due date and currency are optional. Duplicate targets, invalid defaults, missing required mappings and unsupported transformations stop configuration. HTTP PUT atomically replaces the complete set under an exclusive source lock. A processor holds a shared lock while reading and applying its configuration. The version used is the one visible when processing acquires its lock.

## 8. Transformation and validation policies

Only absent keys select configured defaults. Null and empty values retain their distinct meanings. A required field can be satisfied by a valid explicit default. Apply one allowlisted `TRIM`, `UPPER` or `LOWER` rule to compatible text. No expression evaluator or AI is involved. Canonical validation requires nonblank invoice and vendor text of at most 100 and 255 characters. The HTTP policy uses ISO dates. The pure Python interface additionally supports explicitly selected day-first formats. A due date cannot precede the invoice date. Currency defaults to INR when absent and must contain three uppercase ASCII letters.

## 9. Monetary precision

The parser accepts exact decimal text, integers and Decimal values. It rejects binary floats, booleans, negative or nonfinite values, ambiguous formatting, overflow and any value that would require rounding. The ORM and processor share the storage guard. PostgreSQL `NUMERIC(18,2)` permits up to `9999999999999999.99` under this nonnegative policy. JSON responses encode amounts as strings so client number conversion cannot silently alter the response value.

## 10. Duplicate and idempotency guarantees

Identity is `(source_id, invoice_number)`. Equality compares all six canonical fields. The first copy of a consistent new invoice is inserted. Additional identical copies skip. Conflicting new versions are rejected together. For an existing invoice each input is compared with the stored values. No update or deletion occurs. The conflict clause targets only the invoice identity constraint and concurrent winners are read back under READ COMMITTED. The replay test verified original payload, UUID and update timestamp preservation.

## 11. Database transaction boundaries

Standalone `process_batch` owns one session transaction. The tracked runner first commits a visible running attempt and performs extraction outside a database transaction. The runner then uses the same staging logic in a transaction that also persists rejections and finalizes counts. Reads and writes of invoice identities use groups of at most 250. Record failures coexist with valid inserts. A database failure rolls back provisional invoices and evidence. A separate transaction rereads the run under lock after failure, preserving a committed result if acknowledgement was lost. Unconfirmed tracking raises an error with a run ID.

## 12. Pipeline execution lifecycle

Each attempt receives a distinct UUID. `RUNNING` transitions to `SUCCEEDED` for zero rejections, `PARTIAL_SUCCESS` for mixed accepted or skipped and rejected records, or `FAILED` for all-rejected or aborted attempts. Completed outcomes satisfy `received = inserted + duplicates + rejected`. An aborted attempt carries null counts and a safe stage and code. No automatic retry or repair is performed. See the [run guide](docs/PIPELINE_RUNS.md).

## 13. Persistent rejected evidence

A rejection preserves its index, optional worksheet and row, and one or more structured issues with stage, code, message and applicable labels. Rejected raw data is excluded by default. Only a trusted Python caller may opt in for JSON-compatible data. Accepted invoices retain their separate original structured payload. Neither history nor invoice HTTP responses expose the raw columns.

## 14. API summary

All paths are relative to `/api/v1`. See the [ETL API guide](docs/ETL_API.md) for runnable registration, mapping, multipart, alias and query examples.

| Method | Path | Result |
| --- | --- | --- |
| POST | `/data-sources` | Create source, 201 |
| GET | `/data-sources` | Source page |
| GET | `/data-sources/{source_id}` | Source metadata |
| PUT | `/data-sources/{source_id}/mappings` | Complete validated replacement |
| GET | `/data-sources/{source_id}/mappings` | Mapping array |
| POST | `/data-sources/{source_id}/runs` | Execute one bounded request and return the recorded attempt |
| GET | `/pipeline-runs` | History filtered by source and status |
| GET | `/pipeline-runs/{run_id}` | Summary and nullable counts |
| GET | `/pipeline-runs/{run_id}/failed-records` | Ordered rejected positions and issues |
| GET | `/invoices` | Canonical invoice page filtered by source |

Page size defaults to 25 and caps at 100. Offset caps at 100,000. An HTTP 201 execution response means the attempt was recorded. Inspect the run status before assuming financial success. Invalid requests return 4xx. Infrastructure or tracking failures can return 503.

## 15. Final test counts

**369 backend tests passed**, comprising 279 unit and 90 isolated PostgreSQL integration tests. The 332 earlier cases remained enabled. Step 5 added 14 unit and 23 HTTP integration tests. The complete run reported zero skips and failures. All 77 host packages were compatible. Ruff, container dependency checks, Compose validation, six original HTTP checks, live ETL collection reads, frontend lint, formatting, TypeScript, production build and the browser Refresh smoke check passed.

The disposable demonstration produced 90 inserts, four duplicates and six rejections from 100 inputs. Replay produced zero inserts, 94 duplicates and six rejections. PostgreSQL retained 90 invoices. The normal development database retained its identity and zero rows in all five tables. No disposable test or demo databases remained.

## 16. Benchmark results

| Rows | Inserted | Duplicates | Rejected | Extract ms | Process and load ms | HTTP ms | Rows/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 90 | 4 | 6 | 2.64 | 48.36 | 69.52 | 1,438.4 |
| 1,000 | 900 | 40 | 60 | 4.58 | 314.71 | 368.00 | 2,717.4 |
| 5,000 | 4,500 | 200 | 300 | 17.45 | 1,918.95 | 1,865.07 | 2,680.9 |

These are medians of three repetitions per size on the final implementation. The benchmark used an Intel Core i5-12500H with 16 logical processors and 15.7 GiB of physical RAM, Windows 11 build 26300, Python 3.12.4 and PostgreSQL 17.12 in Docker Desktop. No CPU or memory allocation to Docker was assumed.

A newly migrated disposable database started empty. Each measurement used a new source with no matching invoices. Earlier sources stayed in the database until cleanup. The standalone component timings came from a separate execution on another fresh source. The HTTP timer covered the in-process TestClient multipart request through response decoding, including the tracked transaction. Setup, dataset generation, subsequent SQL verification and network transit were outside this timer. Component medians cannot be added to predict HTTP time. Throughput divides input rows by median HTTP seconds.

The generator used seed 20260115. Per 100 rows it produced 90 valid new identities, four exact repetitions, two conflicting versions of a new identity and four invalid rows. The benchmark independently checked stored counts for every source. These local measurements are sensitive to host load and offer no production throughput guarantee. The [Step 5 report](SENTINEL_PHASE_2_STEP_5_IMPLEMENTATION_REPORT.md#development-benchmark) includes the earlier pass and commands.

## 17. Security measures and remaining risks

The API is loopback-oriented, rejects production mode, checks hosts and write origins, and limits execution concurrency. Stream byte counting, multipart validation, generated temporary paths and cleanup protect the input boundary. The client cannot select arbitrary paths, endpoints, authorization values, transformation code or raw retention. Tests exercised secret redaction, malformed data, unsupported destinations, oversized requests, rollback and temporary-file cleanup. No real Gemini or external financial request was made.

There is no production authentication or tenant isolation. Metadata, invoices and source labels can still be sensitive. Before processing private records, establish authorization, access logging, retention, worker isolation and operational controls. Keep the development stack private.

## 18. Known limitations

Inputs are bounded to 10 MiB per file and 10,000 records. Two execution slots are available per process. Parsing and processing use memory and HTTP requests wait synchronously. The public-facing development interface offers only the offline REST example. Live trusted Python requests remain single-page. Currency shape validation is syntactic. Offset pages may shift during writes. Process termination can leave unresolved runs or temporary artifacts. The status page remains a service check.

## 19. Final Phase 2 acceptance

All five implementation steps passed the requested local acceptance checks. The [Step 5 verification report](SENTINEL_PHASE_2_STEP_5_IMPLEMENTATION_REPORT.md) records exact commands, fixture composition, results and limits. The repository contains no new incident system, scheduler, monitoring worker, retry mechanism or AI agent. Step 5 remains uncommitted for review.

## 20. Readiness for Phase 3

The next phase can use the run UUID to connect status and counts with individual failure positions. A malformed file can have a run-level extraction code and no row evidence. A partial run may have exact positions and several validation codes. For example, repeated `invalid_invoice_date` issues can direct a future investigator to compare the source's date format with its configured policy. Such issues are clues and do not establish the cause alone.

A future Sentinel agent could cite authorized run IDs, record positions and observed codes, then request further evidence through restricted tools. Detection, incident grouping, access rules, agent tools and investigation remain unimplemented. Work stops at Phase 2.
