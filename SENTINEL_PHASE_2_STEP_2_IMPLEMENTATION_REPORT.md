# Pipeline Sentinel · Phase 2, Step 2 implementation report

## 1. Executive summary

The backend can read CSV, XLSX, JSON, restricted XML and one REST response into a shared collection of raw records. The offline demonstration extracted the same two fictional bills from each source and caught a malformed CSV row. All **227 backend tests passed**, including 144 new extraction tests and the 83 existing tests.

Extraction runs in memory. The database schema and Phase 1 HTTP routes are unchanged. No records were loaded, no external financial service or Gemini was contacted, and no Step 3 logic was added. The changes remain uncommitted and were not pushed.

## 2. Starting repository state

- The working tree was clean on `main`, tracking `origin/main` at `0d6d4e3`, the Step 1 storage and verification documentation commit.
- Reviewed the [Phase 1 report](SENTINEL_PHASE_1_IMPLEMENTATION_REPORT.md), [Step 1 report](SENTINEL_PHASE_2_STEP_1_IMPLEMENTATION_REPORT.md), roadmap, backend models, configuration, sessions, tests, dependencies and Compose services.
- Step 1 established revision `0002_financial_etl_foundation`, the five source types, invoice and mapping tables, JSONB raw data, Decimal-aware `NUMERIC(18,2)` storage, source-scoped identities, restricted deletion and the transformation allowlist. All remain unchanged.

## 3. Files created and modified

All paths below are relative to the repository root. The change set contains **34 new files and six modified files**.

| Change | Location | Files |
| --- | --- | --- |
| New | `backend/app/pipelines/` | `__init__.py` |
| New | [Extraction package](backend/app/pipelines/extraction) | `__init__.py`, `base.py`, `models.py`, `limits.py`, `errors.py`, `factory.py`, `csv_extractor.py`, `excel_extractor.py`, `json_extractor.py`, `xml_extractor.py`, `api_extractor.py` |
| New | [Unit tests](backend/tests/unit/extraction) | `conftest.py`, `test_contract.py`, `test_csv.py`, `test_excel.py`, `test_json.py`, `test_xml.py`, `test_api_extractor.py` |
| New | [Demo](backend/scripts/demo_extraction.py) and [samples](backend/scripts/samples) | `demo_extraction.py` and the 12 files listed in section 12 |
| New | Documentation | [Extraction guide](docs/EXTRACTION.md) and `SENTINEL_PHASE_2_STEP_2_IMPLEMENTATION_REPORT.md` |
| Modified | Backend dependencies | `backend/pyproject.toml`, `backend/requirements.txt`, `backend/requirements-dev.txt` |
| Modified | Project documentation | [README](README.md), [architecture](docs/ARCHITECTURE.md), [roadmap](docs/PROJECT_ROADMAP.md) |

## 4. Dependency changes

The existing `uv pip compile` workflow produced universal Python 3.12 locks. The development lock uses the runtime requirements as constraints. The local interpreter was Python 3.12.4.

| Library | Manifest range | Locked version and use |
| --- | --- | --- |
| pandas | `>=2.2.3,<4` | 3.1.2, available for data work. Readers avoid dataframe inference to preserve text. |
| openpyxl | `>=3.1.5,<4` | 3.1.5, read-only workbook and date handling |
| defusedxml | `>=0.7.1,<1` | 0.7.1, XML restrictions and XLSX inspection |
| HTTPX | Existing `>=0.28,<1` | 0.29.0, GET and in-process mock transport |

New transitive pins include NumPy 2.6.0, python-dateutil 4.0.0 and et-xmlfile 2.0.0. The existing tzdata pin now applies across platforms. No new AI dependencies were added. The development environment synced successfully, `uv pip check` reported all 76 packages compatible, and the rebuilt backend passed `pip check`. The container's non-writable pip cache produced a warning and pip continued without that cache.

## 5. Extraction architecture

**Why separate readers?** Quoting can make a CSV field span two physical lines. A spreadsheet needs a worksheet, cell positions and types. JSON needs a record collection. Each reader owns these rules, so the caller can use the same operation for all of them.

**What does the abstract base class do?** `Extractor` implements the shared steps of starting a timer, preparing a batch and returning a result. Its abstract `_read` method requires each concrete reader to explain how it obtains the records. `FileExtractor` shares bounded file access. JSON files and REST use the same decoder.

**How does the factory decide?** `get_extractor("CSV")` resolves the existing model enum, looks it up in a five-entry dictionary and constructs the matching reader. Unknown values fail explicitly. No sessions, FastAPI handlers or AI clients participate.

## 6. Shared extraction contract

`extract(source)` returns an `ExtractionResult` with a `SourceType`, file basename or endpoint alias, tuple of records, computed count, duration in milliseconds, metadata and warnings. Each `ExtractedRecord` has a one-based index and a JSON-compatible `raw_data` dictionary. CSV reports the first physical line of the record. Excel reports worksheet and row. Other readers use the collection index. A new batch is allocated per call and a failure gives the caller no partial result.

## 7. Supported formats and configuration

| Type | Configuration and supported structure |
| --- | --- |
| `CSV` | UTF-8 with optional BOM, comma or configured `delimiter`, unique nonblank text headers, strict quote parsing and fixed row width |
| `EXCEL` | Plain XLSX, first worksheet or exact `worksheet`, one-based `header_row` default 1. Ordered cell references, text headers, optional blank rows counted in a warning |
| `JSON` | Array of objects or object containing an array at `records_path`. Dot-separated literal keys only. Nested values survive |
| `XML` | A root containing flat records. `record_element` defaults to `invoice`. Expanded names such as `{urn:billing}bill` support namespaces |
| `REST_API` | Backend-owned `endpoints` mapping keyed by alias. `APIEndpoint` supports an HTTPS URL, safe `params`, protected `authorization` and optional `records_path` |

The [guide](docs/EXTRACTION.md) includes working Python examples and the exact supported subset.

## 8. Raw values and financial precision

**How do raw records survive?** The reader pairs the original field name with its source value. The sample key `bill_no` stays `bill_no`. Text identifiers retain leading zeros. CSV fields and XML text stay strings. Empty fields in these formats become `""`. Missing XML and JSON fields remain absent. JSON null and empty XLSX cells become `None`.

JSON integers and booleans keep their types. Decimal and exponent tokens are checked with `Decimal` and retained as strings with their original scale. Workbook decimal tokens come directly from worksheet XML. Typed dates and times become ISO strings. Formatting already lost by the workbook producer cannot be recovered. The structured record preserves data for future JSONB use. It cannot reconstruct the original bytes or tell a decimal token from identical string content.

**Why separate transformation?** A malformed row prevents a reliable reading. A negative amount in a structurally valid row can still be read exactly. Keeping the original data lets the next stage report a financial problem at the right source position without changing the evidence.

## 9. Resource limits

`ExtractionLimits` accepts positive overrides per reader. Defaults are 10 MiB per file, 10 MiB per HTTP body, 10,000 records, JSON/XML depth 32, 15 seconds per HTTP timeout operation, 50 MiB declared XLSX expansion, 512 archive members, worksheet row position 100,000, 1,024 tabular columns and 500,000 cells. The XML grammar separately allows only root, record and field levels.

Files are read with a one-byte overflow check. HTTP lengths and streamed chunks are bounded. JSON depth is scanned before decoding. Counts are checked as records are added and after decoding the selected JSON array. ZIP metadata and actual worksheet coordinates are checked before row expansion. Overflows fail extraction. Section 16 covers remaining allocation risks.

## 10. Security decisions

- Backend callers control file paths and endpoint configuration. There is no upload or arbitrary URL route. Requests accept only a configured alias. HTTPS and port 443 are required for live public endpoints. User information, URL query strings and fragments are rejected.
- All resolved addresses must pass public-address checks. The transport pins one checked address, keeps the original HTTP Host and TLS server name, verifies certificates and ignores environment proxies. Redirects and retries are disabled. Explicit development loopback and injected HTTPX mocks have separate, limited allowances.
- Authorization goes through a protected configuration field. The reader emits no payload or header logs. Tests check rejection and redaction with synthetic markers. The demo preview is limited to fictional records.
- XML rejects DTDs, external entities, duplicate fields, attributes, processing instructions, mixed content and unsupported nesting. The XML reader performs no XPath execution or network retrieval.
- The workbook reader rejects legacy formats, VBA packages, encrypted entries, unsupported compression, ambiguous members and selected-sheet formulas or error cells. It reads ZIP members in memory.
- Git ignores private environment files. A local scan compared configured secrets and common credential patterns against changed and new files, including unpacked workbook members, captured demo output and available Compose logs. No matches were found. The check covers available logs and known patterns only.

## 11. Error handling

`ExtractionError` carries a machine-readable `code` and a sanitized message. Unknown type, unreadable file, invalid syntax, incompatible shape and resource overflow have separate identifiers. API errors add an optional status. HTTP 401/403, 429 and timeouts have specific subclasses. A 404, a server failure, a redirect or a connection failure raises `ExternalAPIError`. Invalid response JSON uses the same source errors as a local JSON file.

**How could this help a future AI agent?** A future run log could record a source alias, stage, error code and safe position. For example, `invalid_source_structure` at line 2 tells an investigator to examine row width before looking at invoice rules. HTTP 429 would point to upstream throttling instead. This step creates no run logs, incident or AI investigation.

## 12. Synthetic datasets and demonstration

| Files in `backend/scripts/samples` | Observed behavior |
| --- | --- |
| `invoices.csv`, `invoices.xlsx`, `invoices.json`, `invoices.xml`, `api_response.json` | Two equivalent records per source. The first contains `bill_no="000123"`, `supplier="Fablefinch, Ltd"` and `amt="25000.50"`. |
| `empty.csv`, `business_invalid.csv` | Zero rows for headers alone. The second file retains `-12.30` and `2026-02-31` successfully. |
| `missing_columns.csv`, `duplicate_headers.csv` | Wrong width and duplicate names fail explicitly. |
| `invalid.json`, `invalid.xml`, `unexpected_api.json` | Malformed documents and a non-array API collection fail explicitly. |

The host and Compose demos exited 0. Both printed previews and the expected `invalid_source_structure` error for line 2. Oversize cases use lowered limits, generated workbooks or streamed mock responses to avoid large fixture files.

## 13. Actual tests and results

| Check | Result |
| --- | ---: |
| Ruff lint | Passed |
| Ruff format check | 46 files already formatted |
| REST extraction | 45 passed |
| Shared contract and factory | 22 passed |
| CSV | 18 passed |
| XLSX | 22 passed |
| JSON | 21 passed |
| XML | 16 passed |
| **Focused extraction suite** | **144 passed** |
| Existing unit suite | 46 passed |
| Isolated PostgreSQL integration suite | 37 passed |
| **Complete backend suite** | **227 passed, 0 skipped, 0 failed** |

The first combined collection found a module-name collision with the original `test_api.py`. The new test was renamed `test_api_extractor.py`. The subsequent full run passed in 11.94 seconds. The existing tests and isolated database fixtures were unchanged. All REST responses were mocked. The existing autouse Gemini client mock stayed in place.

## 14. Existing functionality verification

Compose configuration validation passed. Only the backend service was rebuilt and recreated. The backend and existing PostgreSQL container were healthy. The frontend remained running.

| Local GET | Observed result |
| --- | --- |
| `/` | 200 |
| `/api/v1/health/live` | 200, alive |
| `/api/v1/health/ready` | 200, ready |
| `/api/v1/system/status` | 200, database connected, AI connectivity `not_checked` |
| `/docs`, `/openapi.json` | Both 200. Swagger UI present. OpenAPI listed the four existing application routes. |

`git diff --check` passed. The dependency changes, documentation diff and untracked file list were reviewed. No existing API, UI, database model, migration, secret or Compose configuration file was changed.

## 15. Database migration status

`alembic current` and `alembic heads` both reported `0002_financial_etl_foundation (head)`. `alembic check` detected no new upgrade operations. No migration was added or edited.

Read-only queries before and after verification showed zero rows in each of `data_sources`, `invoices` and `schema_mappings`. The number of `sentinel_test_*` databases was zero both times. Integration tests used their existing unique, disposable databases on loopback. The development database and named volume were preserved.

## 16. Known limitations

- The result is in memory. JSON builds a complete document before the record count check. CSV constructs an individual row before the width check and uses the interpreter's field size limit. The ZIP directory, workbook metadata and shared strings can consume memory before all limits apply. Use isolated workers and system budgets for untrusted uploads.
- XLSX supports ordinary, explicitly positioned cells. The reader uses an internal openpyxl worksheet path to inspect original number tokens. Retest this when upgrading openpyxl. Display formatting and prior rounding are unrecoverable.
- XML supports flat direct records only. JSON traversal is limited to literal keys. Structured records preserve neither source bytes nor every original type distinction.
- REST takes one uncompressed HTTP 200 JSON page per call. It uses a single checked address. Per-operation timeouts do not bound DNS or total wall time. Live third-party behavior was intentionally untested. Use production egress controls and trusted endpoint configuration before deployment.
- No mapping, financial rules, invoice reconciliation, database loading, execution API, scheduling, incident creation or automated remediation is included.

## 17. Reproducing verification

Use the existing private development configuration. Start in the repository root with PostgreSQL already running under Compose and a Python 3.12 virtual environment in `backend/.venv`. See the [setup guide](README.md) for initial setup and lock regeneration.

```powershell
docker compose config --quiet
docker compose up -d --no-deps --build --wait backend
docker compose exec -T backend python -m pip check
docker compose exec -T backend python -m scripts.demo_extraction
docker compose exec -T backend alembic current
docker compose exec -T backend alembic heads
docker compose exec -T backend alembic check

Set-Location backend
uv pip sync requirements-dev.txt
uv pip check
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\python.exe -m scripts.demo_extraction
.\.venv\Scripts\python.exe -m pytest tests/unit/extraction -q
.\.venv\Scripts\python.exe -m pytest tests/unit --ignore=tests/unit/extraction -q
```

Use a local PostgreSQL role with database creation privileges. Run these commands from `backend` in a fresh PowerShell session.

```powershell
$env:TEST_POSTGRES_URL = 'local'
$env:DATABASE_HOST_OVERRIDE = '127.0.0.1'
try {
    .\.venv\Scripts\python.exe -m pytest tests/integration -q
    .\.venv\Scripts\python.exe -m pytest -q
} finally {
    Remove-Item Env:TEST_POSTGRES_URL, Env:DATABASE_HOST_OVERRIDE -ErrorAction SilentlyContinue
}
Set-Location ..
foreach ($route in '/', '/api/v1/health/live', '/api/v1/health/ready', '/api/v1/system/status', '/docs', '/openapi.json') {
    $response = Invoke-WebRequest -UseBasicParsing -Uri ("http://127.0.0.1:8000" + $route)
    Write-Output "$route $($response.StatusCode)"
}
git check-ignore -v .env backend/.env
git diff --check
git diff --stat
git status --short --untracked-files=all
```

For the data check, run the following query through an authorized read-only connection to the development database before and after testing.

```sql
SELECT (SELECT version_num FROM alembic_version) AS revision,
       (SELECT count(*) FROM invoices) AS invoices,
       (SELECT count(*) FROM data_sources) AS sources,
       (SELECT count(*) FROM schema_mappings) AS mappings,
       (SELECT count(*) FROM pg_database WHERE datname LIKE 'sentinel_test_%') AS test_databases
```

For the credential check, capture `docker compose logs --no-color` and the demo output in memory. Compare them, the modified and untracked files and each XLSX member against configured secret values and credential patterns. Report only matching locations. Avoid printing secrets or raw logs.

## 18. Acceptance checklist

- [x] Five readers share a factory, record model, result count, timing, metadata and typed errors.
- [x] Original field names, source positions and available precision are preserved.
- [x] Malformed and over-limit inputs fail explicitly. Structurally readable but financially invalid records still extract.
- [x] DTD and external entity cases fail. Untrusted REST destinations, redirects and credential leakage have regression tests.
- [x] Equivalent synthetic samples, offline demo, guide, architecture and roadmap are present.
- [x] All 83 previous tests and 144 new tests passed together. Phase 1 routes remain available.
- [x] Database revision, schema and development table counts were checked. Extraction has no persistence or Gemini calls.
- [x] No Step 3 implementation, commit or push.

## 19. Readiness for Step 3

The extraction boundary is ready for the next stage. A future caller can pass each original record, its source and its location to mapping and validation code while retaining the raw data for traceability. The intentionally invalid business example provides a regression case for that boundary. Work stops at extraction.
