# Pipeline Sentinel · Phase 2, Step 3 implementation report

## 1. Executive summary

The backend now accepts a Step 2 extraction result, applies explicit source mappings, validates invoices and commits eligible records to PostgreSQL. Replaying the synthetic batch produced zero additional invoices. **313 tests passed**, comprising all 227 existing tests and 86 new tests. The development database retained its identity, empty financial tables and migration revision.

The service is callable from Python. This step adds no public ETL route, orchestration, persistent execution or rejection history, incident, AI call or migration. Changes are uncommitted and have not been pushed.

## 2. Starting repository state

The working tree was clean on `main` at `c09a4b8`, tracking `origin/main`. The five Step 2 commits superseded the earlier report's uncommitted snapshot. Inspection covered the previous [Phase 1](SENTINEL_PHASE_1_IMPLEMENTATION_REPORT.md), [Step 1](SENTINEL_PHASE_2_STEP_1_IMPLEMENTATION_REPORT.md) and [Step 2](SENTINEL_PHASE_2_STEP_2_IMPLEMENTATION_REPORT.md) reports, extractor contracts and samples, ORM constraints, session factory, dependencies, documentation and test isolation. The existing backend and PostgreSQL services were healthy.

## 3. Files created and modified

| Change | Files relative to the project root |
| --- | --- |
| New processing package | [backend/app/pipelines/processing](backend/app/pipelines/processing) containing `__init__.py`, `validation.py`, `mapping.py`, `loading.py`, `models.py` and `service.py` |
| New demo and input | [demo_processing.py](backend/scripts/demo_processing.py), [processing.csv](backend/scripts/samples/processing.csv) |
| New tests | [test_processing.py](backend/tests/unit/test_processing.py), [test_invoice_processing.py](backend/tests/integration/test_invoice_processing.py) |
| New documentation | [Financial processing guide](docs/FINANCIAL_PROCESSING.md) and this report |
| Modified | [Invoice model](backend/app/models/invoice.py), [README](README.md), [architecture](docs/ARCHITECTURE.md), [extraction guide](docs/EXTRACTION.md), [roadmap](docs/PROJECT_ROADMAP.md) |

Twelve new and five modified files. Dependencies, existing tests, extraction code, Alembic revisions, private settings, API routes and frontend remain unchanged.

## 4. Architectural decisions

`process_batch(source_id, batch, session_factory, *, date_format=DateFormat.ISO)` uses the project's synchronous SQLAlchemy factory. The service handles the session and configuration. The mapping and validation functions work independently of PostgreSQL. The loader performs set-based reads and writes. The service consumes existing records without reopening sources. Python and Pydantic keep exact values and explicit missing-value semantics. pandas remains available for future profiling.

## 5. Canonical invoice schema

The strict, frozen `CanonicalInvoice` contains exactly six business fields. `invoice_number` and `vendor_name` require nonblank strings of at most 100 and 255 characters. `invoice_date` is a Python date and `due_date` is an optional date. `amount` is a Decimal. `currency` requires three uppercase ASCII letters. No currency registry or conversion is applied. Source UUID, payload and position stay separate from the financial values.

## 6. Schema mapping configuration

A mapping translates a supplier label such as `bill_no` to `invoice_number`. The value `"000123"` stays text. The service checks source existence, active status and source type, then reads the source's mappings once. The query fetches up to seven rows because six distinct targets are the maximum. Source labels match case exactly. Duplicate sources or targets, unknown targets, missing required target mappings, unknown rules and invalid defaults stop the batch before any insert. No names are inferred.

## 7. Transformation rule execution

Select a source value or default, enforce source presence when required, then apply the single registered rule before canonical validation. `TRIM` removes surrounding whitespace. `UPPER` and `LOWER` change case. Only strings receive text rules. Null stays null when permitted. The registry contains the three existing enum values and executes no expressions. Transformations build separate values and preserve the original record.

## 8. Monetary precision policy

Binary floating-point can approximate a value such as 0.10. Decimal represents its base-ten digits exactly. The parser accepts integers, Decimal and unformatted decimal text up to 128 characters, including scientific notation. It rejects floats, booleans, nonfinite numbers, formatted currency and malformed strings. Step 2 supplies text or integers in raw JSON.

The ORM and loader share `check_amount`. Zero through `9999999999999999.99` is valid when exact to cents. `1.100` equals `1.10` and `1.101` fails because storage would require rounding. A dedicated decimal context makes the check independent of caller precision. Canonical JSON represents money as text. JSONB retains the raw spelling available after extraction.

## 9. Date normalization policy

ISO `YYYY-MM-DD` is the default. Choose `DateFormat.DAY_SLASH` or `DAY_DASH` explicitly for `DD/MM/YYYY` or `DD-MM-YYYY`. The same policy covers both fields and defaults. ISO also accepts the exact spreadsheet suffix `T00:00:00`. The pure validator accepts dates and naive midnight datetimes. Other times, time zones, impossible dates and a due date before issue are rejected. No locale guessing occurs.

## 10. Default-value policy

Only an absent key selects its explicit default, which may satisfy a required source value. Each default is validated before processing, including its text rule. Null, empty and whitespace-only values never select a default. Required source values reject these cases. An absent optional key is omitted. Final validation still requires invoice number, vendor, issue date and amount. Omitted currency becomes INR. Due date permits absence or null. Empty date strings fail.

## 11. Record validation and error codes

A missing required value produces `missing_required_source`. Incompatible text rules produce `unsupported_value_type`. Mapping errors stop that row before canonical validation. Canonical issues include `missing_canonical_field`, `invalid_invoice_number`, `invalid_vendor_name`, `invalid_amount`, `amount_precision`, `amount_overflow`, `invalid_invoice_date`, `invalid_due_date`, `due_before_invoice` and `invalid_currency`. Invalid raw data yields `invalid_raw_payload`. A rejected row remains in the result while other rows proceed.

The [error table](docs/FINANCIAL_PROCESSING.md#outcomes-and-evidence) lists configuration and batch codes separately. Messages omit submitted values and driver details. Outcomes contain positions and each issue includes its stage, code, message and relevant field names.

## 12. Duplicate and conflict handling

Identity is `(source_id, invoice_number)`. Equality compares all six canonical fields. Raw formatting, UUIDs and timestamps do not decide equality. A repeated invoice with the same values adds no information and is skipped. A different amount under that identity could change financial totals and produces `conflicting_duplicate`.

For a new identity with a single valid version, the first occurrence supplies the stored raw payload. Repetitions are skipped. If competing valid versions exist without an authoritative invoice, all are rejected. With a stored invoice, each incoming version is compared against that row. No existing data is overwritten.

## 13. Idempotency guarantees

Idempotency means repeating ingestion with the same data and configuration leaves the stored invoices unchanged. A successful first insertion becomes an identical duplicate on replay. The integration tests also verified that the stored UUID, original payload and update timestamp remained unchanged. Another source may reuse the same invoice number.

## 14. Concurrency behaviour

The design assumes PostgreSQL READ COMMITTED. The loader queries sorted groups of up to 250 identities and inserts eligible rows with a conflict clause targeting only `uq_invoices_source_number`. Returned identifiers confirm provisional inserts. For a race, a new statement reads the committed winner and compares the actual canonical values. If a winner vanishes, the operation fails with `concurrent_change`. No automatic retry runs.

Two simultaneous transactions were synchronized immediately before their inserts. With equivalent amounts there was one insert and one skip. With different amounts there was one insert and one rejection. Both tests verified that the database held the winning record's own raw payload.

## 15. Database transaction policy

One fresh session and transaction covers each call. Shared locks protect the source, selected mappings and existing invoices. A transaction keeps changes provisional until commit. An unexpected database failure cancels pending work, including earlier successful chunks. Record validation failures cause no bad SQL writes. The service finishes building outcomes inside the transaction and returns counts only after commit.

A real foreign-key failure injected at the second chunk rolled back the first 250 writes. A simulated SQLAlchemy error immediately before commit also left zero rows. Both produced `database_failure` without success counts. As with any connection loss while a commit is in flight, a client may need to reconcile the actual database state.

## 16. Processing result contract

`ProcessingResult` includes source UUID, duration in milliseconds, ordered outcomes and computed received, inserted, duplicate and rejected counts. The three exclusive statuses are `INSERTED`, `SKIPPED_DUPLICATE` and `REJECTED`. Every successful result satisfies `received_count = inserted_count + duplicate_count + rejected_count`.

Outcomes carry the original index, physical row and worksheet when available, and structured issues. Recursive copies preserve nested data. Raw payloads are excluded from representation and serialization. Rejections stay in memory. A future investigation could use an error code and position to retrieve authorized evidence and distinguish a supplier input problem from a mapping error. No agent receives these data in Step 3.

## 17. Synthetic demonstration results

The six-row [sample](backend/scripts/samples/processing.csv) ran twice through the real CSV extractor and PostgreSQL service in one disposable database.

| Pass | Received | Inserted | Skipped | Rejected |
| --- | ---: | ---: | ---: | ---: |
| First | 6 | 1 | 1 | 4 |
| Repeat | 6 | 0 | 2 | 4 |

Both passes reported two conflicting duplicates, one invalid amount and one invalid invoice date. A development run initially exposed strict Pydantic validation of a SQLAlchemy row mapping during replay. Converting the six selected columns to a dictionary resolved it. The verified demo exited successfully, checked exactly one stored invoice and removed its database.

## 18. Actual automated test results

| Check | Observed result |
| --- | --- |
| `uv pip check` | 76 compatible packages |
| Ruff lint and formatting | Passed, 55 files already formatted |
| New processing unit tests | 75 passed |
| New PostgreSQL processing tests | 11 passed |
| Focused Step 2 extraction suite | 144 passed |
| Complete backend suite | **313 passed in 15.17 seconds**, zero failures or skips |

The focused runs are subsets of the full suite. The complete count is 227 original tests plus 86 new tests. Coverage includes empty, mixed, all-valid and all-rejected batches, source mismatch, configuration errors, exact amounts, explicit dates, nested raw evidence, chunking, concurrency and rollback.

## 19. Existing functionality verification

All six local GET checks returned HTTP 200. OpenAPI retained the four existing application paths. System status reported `connected` for PostgreSQL and `not_checked` for Gemini. The extraction demo read two equivalent invoices from each format and caught the expected malformed CSV. CSV, XLSX, JSON, XML and mocked REST each produced two equivalent persisted invoices under separate sources and two skips on replay in the integration test. No external financial service or real Gemini request was used.

## 20. Database preservation evidence

Read-only observations on the original local PostgreSQL service before and after the test and demonstration runs were identical.

| Observation | Before | After |
| --- | ---: | ---: |
| `sentinel_db` database OID | 16384 | 16384 |
| `data_sources` rows | 0 | 0 |
| `schema_mappings` rows | 0 | 0 |
| `invoices` rows | 0 | 0 |
| Matching disposable test or demo databases | 0 | 0 |

The integration fixtures used generated `sentinel_test_` names. The demo generated a `sentinel_demo_` name and could clean it up only after successful creation. The existing database and Docker volume were preserved.

## 21. Migration status

`alembic current` and `alembic heads` both reported `0002_financial_etl_foundation (head)`. `alembic check` reported no new upgrade operations. No schema changes were necessary. The Invoice model change shares the Python amount guard without changing the table definition.

## 22. Security checks

The local credential scan found no configured secret matches or recognized credential patterns in the worktree changes and captured Compose logs. Git ignores root and backend private environment files. The service uses parameterized SQLAlchemy operations, an explicit transformation registry, fixed messages and payload-excluding serialization. REST tests use in-process HTTPX mocks. The existing autouse Gemini mock remains intact. No private settings were changed. This scan covers available logs and selected patterns only.

## 23. Known limitations

- One batch holds up to 10,000 extracted records, their copies and decisions in memory. Keep Step 2 byte and depth controls in force. This service is for trusted backend callers.
- Invalid Python objects outside the raw JSON contract are rejected by position with an empty diagnostic payload. Valid raw records retain independent copies. Worksheet and source labels can themselves be sensitive.
- Only the documented single date policy per batch, six canonical fields and three text rules are supported. Currency syntax does not verify registry membership.
- Stable mapping configuration is assumed. Shared locks on fetched rows do not prevent a concurrent new mapping. Lock contention, stronger isolation and connection failures can cause batch errors.
- Demo cleanup needs local database creation rights and normal process termination. Production access controls, retention, workload limits and durable failure tracking remain future work.

## 24. Exact verification commands

Run in a fresh PowerShell session at the repository root with the existing Compose services and development virtual environment available. The read-only query at the end was also run before implementation.

```powershell
Set-Location backend
$env:DATABASE_HOST_OVERRIDE='127.0.0.1'
$env:TEST_POSTGRES_URL='local'
$ErrorActionPreference='Stop'
uv pip check
if ($LASTEXITCODE) {throw 'Verification failed'}
.\.venv\Scripts\ruff.exe format app/pipelines/processing tests/integration/test_invoice_processing.py
.\.venv\Scripts\ruff.exe check .
if ($LASTEXITCODE) {throw 'Verification failed'}
.\.venv\Scripts\ruff.exe format --check .
if ($LASTEXITCODE) {throw 'Verification failed'}
foreach ($path in @("tests/unit/test_processing.py","tests/integration/test_invoice_processing.py","tests/unit/extraction","tests")) {
    .\.venv\Scripts\python.exe -m pytest $path -q --tb=short
    if ($LASTEXITCODE) {throw 'Verification failed'}
}
.\.venv\Scripts\python.exe -m scripts.demo_processing
if ($LASTEXITCODE) {throw 'Verification failed'}
.\.venv\Scripts\python.exe -m scripts.demo_extraction
Set-Location ..
$ErrorActionPreference = 'Stop'
docker compose exec -T backend alembic current
if ($LASTEXITCODE) {throw 'Verification failed'}
docker compose exec -T backend alembic heads
if ($LASTEXITCODE) {throw 'Verification failed'}
docker compose exec -T backend alembic check
if ($LASTEXITCODE) {throw 'Verification failed'}
foreach ($route in '/', '/api/v1/health/live', '/api/v1/health/ready', '/api/v1/system/status', '/docs', '/openapi.json') {
    $r = Invoke-WebRequest -UseBasicParsing -Uri ("http://127.0.0.1:8000" + $route) -TimeoutSec 10
    Write-Output "$route $($r.StatusCode)"
    if ($route -eq '/api/v1/system/status') {
        $state = $r.Content | ConvertFrom-Json
        Write-Output "$($state.database.status) $($state.ai.connectivity)"
    }
    if ($route -eq '/openapi.json') {Write-Output (($r.Content | ConvertFrom-Json).paths.PSObject.Properties.Name -join ', ')}
}
@'
BEGIN READ ONLY;
SELECT version_num FROM alembic_version;
SELECT current_database(), (SELECT oid FROM pg_database WHERE datname=current_database()), (SELECT count(*) FROM data_sources), (SELECT count(*) FROM schema_mappings), (SELECT count(*) FROM invoices);
SELECT count(*) FROM pg_database WHERE datname LIKE 'sentinel_test_%' OR datname LIKE 'sentinel_demo_%';
COMMIT;
'@ | docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At'
git status -sb --untracked-files=all
git diff --stat
```

The following local scan keeps configured secrets and captured logs in memory. It prints only matching locations on failure. Run it from the repository root before staging.

```powershell
@'
from pathlib import Path
from subprocess import check_output
import re
from dotenv import dotenv_values
private = [value.encode() for key,value in dotenv_values(".env").items() if value and any(tag in key for tag in ("PASSWORD","TOKEN","SECRET","API_KEY","DATABASE_URL"))]
assert private
patterns = [rb"AIza[\w-]{30,}",rb"gh[pousr]_[a-zA-Z0-9_]{24,}",rb"github_pat_[a-zA-Z0-9_]{40,}",rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",rb"postgres(?:ql)?(?:\+psycopg)?://[^/\s:@]+:[^@\s]+@",rb"(?i)bearer\s+[\w.-]{20,}",rb"AKIA[A-Z0-9]{16}"]
def check(name, data):
    if any(value in data for value in private) or any(re.search(pattern,data) for pattern in patterns):
        raise SystemExit("Review "+name)
files=check_output(["git","ls-files","-m","-o","--exclude-standard","-z"]).decode().strip("\0").split("\0")
for name in files:
    check(name,Path(name).read_bytes())
logs=check_output(["docker","compose","logs","--no-color"])
assert logs
check("Compose logs",logs)
print("No matching credentials:",len(files),"changed and new files,",len(logs.splitlines()),"Compose log lines.")
'@ | .\backend\.venv\Scripts\python.exe -
if ($LASTEXITCODE) {throw 'Verification failed'}
git check-ignore -v .env backend/.env
git ls-files -- '.env' '*/.env'
git diff --check
```

## 25. Acceptance checklist

- [x] Existing extracted data flows through source validation, explicit mappings and the three allowlisted rules.
- [x] Decimal precision, dates, text, currency, defaults, raw evidence and source positions are checked.
- [x] Valid invoices persist. Identical duplicates skip. Competing versions fail without updates.
- [x] Replay, bounded inserts, concurrent winners, rollback, count invariants and all five source types are tested.
- [x] All original tests and new tests pass. Existing endpoints, schema and development data were checked.
- [x] There are no real model calls, execution APIs, persistent failure records or Step 4 features.

## 26. Readiness for Step 4

A future execution tracker can consume the committed counts, per-record status, positions and safe issue codes while treating batch failures separately. Decisions about persistent evidence, redaction, retention and authorization remain open. Implementation stops at Step 3.
