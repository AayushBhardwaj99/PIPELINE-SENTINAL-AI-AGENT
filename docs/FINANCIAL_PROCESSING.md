# Processing extracted invoices

A supplier calls a column `bill_no`. The invoice table calls it `invoice_number`. A **schema mapping** tells the processor that these two names mean the same thing for one source. When the supplier sends `"000123"`, that identifier remains text throughout processing.

## Try the disposable example

Install the [backend requirements](../README.md#windows-powershell-development) and start local PostgreSQL. From `backend`, run the following in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m scripts.demo_processing
```

The [demo](../backend/scripts/demo_processing.py) only accepts a loopback PostgreSQL configuration without URL options. The role needs permission to create databases. It connects to the maintenance database, creates a random `sentinel_demo_<uuid>` database, migrates it, registers a synthetic CSV source and explicitly adds its mappings. It reads [six fictional records](../backend/scripts/samples/processing.csv) with the Step 2 CSV extractor and processes them twice. Cleanup disposes the engine and drops only the database created by this invocation. An abrupt process termination can interrupt cleanup.

| Pass | Received | Inserted | Identical | Rejected |
| --- | ---: | ---: | ---: | ---: |
| First | 6 | 1 | 1 | 4 |
| Repeat | 6 | 0 | 2 | 4 |

`000123` appears with two spellings of the same amount and supplier. After trimming and exact parsing, the records agree. `000124` carries two different amounts. Both versions are rejected. The remaining rows contain a negative amount and an impossible date. The demo checks the final row count and prints only counts and error codes.

## Call the service

Use an active registered source, its previously obtained [ExtractionResult](EXTRACTION.md), and the application's synchronous SQLAlchemy `sessionmaker`. Calling the service **commits eligible invoices**. Use a disposable database for experiments.

```python
from app.pipelines.processing import BatchError, DateFormat, process_batch

def process_existing_result(source_id, extraction_result, session_factory):
    try:
        result = process_batch(
            source_id, extraction_result, session_factory, date_format=DateFormat.ISO
        )
    except BatchError as error:
        print(error.code)
        raise
    print(result.model_dump_json(exclude={"outcomes"}))
    return result
```

The standalone service processes up to 10,000 records from one source. It takes an already extracted batch and never fetches files or calls an external service. The [local ETL API](ETL_API.md) invokes the tracked runner and reuses the same processing logic. Its mapping PUT validates the whole set under an exclusive source lock. The shared processing lock prevents a mid-processing replacement. An edit committed while the file is still being extracted can apply to that run.

## Configure fields explicitly

The following example works with the Step 2 invoice samples. The last two mappings are optional. A source can omit both of them entirely.

| Source field | Target field | Rule | Required source value | Explicit default |
| --- | --- | --- | --- | --- |
| `bill_no` | `invoice_number` | none | yes | none |
| `supplier` | `vendor_name` | `TRIM` | yes | none |
| `issued_on` | `invoice_date` | none | yes | none |
| `amt` | `amount` | none | yes | none |
| `due` | `due_date` | none | no | none |
| `money` | `currency` | `UPPER` | no | `inr` |

Each row corresponds to one existing `SchemaMapping` with the source UUID. For example, an administrator could associate this mapping with the source during setup.

```python
from app.models import SchemaMapping, Transformation

mapping = SchemaMapping(
    source_id=source_id, source_field="supplier", target_field="vendor_name",
    transformation=Transformation.TRIM, is_required=True,
)
```

The processor checks source identity, active status and extraction type, reads mappings once and validates them before writes. Source fields are case-sensitive. Only the six targets above are allowed. The first four need mappings even when `is_required` is false. Source and target names must each be unique within the configuration. There is no automatic matching or identity fallback. Extra raw keys survive in evidence.

### Value selection and rule order

1. Look up the exact key. If absent, use its explicit default when configured. A valid default can satisfy a required field. All configured defaults are checked individually before processing, even when unused.
2. A still-absent optional key is omitted from canonical input. An absent required key, explicit null or whitespace-only required value yields `missing_required_source`. A present null or empty string never invokes the default.
3. Apply at most one configured rule to non-null text, including default text. `TRIM` removes surrounding whitespace, `UPPER` uppercases and `LOWER` lowercases. No rule runs implicitly. A non-text value sent to a text rule fails with `unsupported_value_type`. Rule names come from the existing allowlist. No expression is evaluated.
4. If mapping and transformation succeeded, validate all canonical fields together. Optional source fields can still be mandatory in the invoice. A missing amount fails even when its mapping allows absence. An absent currency becomes `INR`, a present null currency fails and an explicit empty due date fails. Optional due date accepts null.

## Canonical values

- **Invoice number and vendor** are nonblank strings of at most 100 and 255 characters respectively. No automatic trimming, case change or truncation occurs. A numeric spreadsheet identifier needs correction at the source if its original leading zeros matter.
- **Amount** accepts integers, `Decimal` and plain numeric strings up to 128 characters. Text supports an optional minus sign, ASCII digits, an optional decimal fraction and an optional scientific exponent. No whitespace, grouping, symbols or currency guessing. Binary floats and booleans fail. Decimal arithmetic preserves base-ten values exactly. The shared ORM guard requires a finite value from zero through `9999999999999999.99`, exactly representable to cents. `1.100` is valid and becomes `"1.10"` in canonical JSON. `1.101` is rejected before PostgreSQL could round it. Step 2 raw records use JSON integers or decimal text. A Python Decimal is supported by the pure parser, outside the raw JSON contract.
- **Dates** become Python `date` objects. Choose one policy for both dates and all defaults in a batch. `DateFormat.ISO` accepts `YYYY-MM-DD` and spreadsheet-style `YYYY-MM-DDT00:00:00`. `DAY_SLASH` accepts `DD/MM/YYYY` and `DAY_DASH` accepts `DD-MM-YYYY`. Thus `01/02/2026` is 1 February only under `DAY_SLASH`. The pure validator also accepts Python dates and naive midnight datetimes. Time zones, other times and impossible dates fail. The due date must be on or after the invoice date.
- **Currency** requires three uppercase ASCII letters. Only an explicit rule changes case. This checks syntax only. Currency registry checks and conversion are outside scope.

Pure Python and Pydantic keep text, nulls, integers and Decimal values distinct. pandas remains available for future profiling.

## Identity, conflicts and transactions

An invoice belongs to one `(source_id, invoice_number)`. Equality compares number, vendor, invoice date, due date, amount and currency. Raw formatting, database UUID and timestamps are excluded.

| Situation | Decision |
| --- | --- |
| One new valid version, possibly repeated | Insert its first occurrence with the first original payload. Skip identical later occurrences. |
| Several valid versions disagree and no row exists | Reject every competing occurrence with `conflicting_duplicate`. |
| An invoice already exists | Compare each valid occurrence with the stored version. Skip matches and reject differences. Preserve the original row and payload. |

Invalid rows are rejected before grouping. Results follow input order. **Idempotency** means replaying an unchanged batch with the same settings leaves stored invoices unchanged. The outcome of a previously inserted row becomes `SKIPPED_DUPLICATE` on replay.

The service opens one fresh session and transaction. It takes shared row locks on the source, retrieved mappings and existing invoices. It processes sorted identities in chunks of up to 250 using bound SQLAlchemy statements. A targeted `ON CONFLICT ON CONSTRAINT uq_invoices_source_number DO NOTHING RETURNING invoice_number` handles competing inserts. Under PostgreSQL READ COMMITTED, a separate query can see a committed winner that appeared after the initial read. The losing writer compares the actual stored values. A disappearing winner aborts the batch. Other integrity failures propagate as batch failures.

There is no unconditional update, automatic retry or inner commit. Record errors do not abort valid writes. A database error rolls back pending work. Successful counts are returned only after commit. A lost connection during commit can leave the actual outcome uncertain. Inspect stored identities before deciding whether to replay. The design assumes stable mapping configuration during a batch. Row locks alone do not prevent new mapping rows, and stronger isolation can produce transaction errors.

## Outcomes and evidence

`ProcessingResult` includes `source_id`, `duration_ms`, ordered `outcomes` and computed counts. Every successful call satisfies `received_count = inserted_count + duplicate_count + rejected_count`. Each outcome carries the original one-based record index, optional row and worksheet, status and a tuple of issues. Each issue gives the stage, stable code, safe message and relevant source and target fields.

| Level | Examples |
| --- | --- |
| Source or configuration | `ConfigurationError` with `unknown_source`, `inactive_source`, `source_type_mismatch`, `invalid_date_policy`, `missing_mapping`, `ambiguous_mapping`, `unsupported_target`, `unsupported_rule` or `invalid_default` |
| Batch | `BatchError` with `batch_limit`, `invalid_batch_data`, `concurrent_change` or `database_failure`. No result counts. Configuration errors also inherit from `BatchError`. |
| Mapping and validation | `REJECTED` with `invalid_raw_payload`, `missing_required_source`, `unsupported_value_type`, `missing_canonical_field`, `invalid_invoice_number`, `invalid_vendor_name`, `invalid_amount`, `amount_precision`, `amount_overflow`, `invalid_invoice_date`, `invalid_due_date`, `due_before_invoice` or `invalid_currency` |
| Loading | `INSERTED`, `SKIPPED_DUPLICATE` or `REJECTED` with `conflicting_duplicate` |

A recursive copy retains the original JSON-compatible record and nested fields. Accepted invoices store this copy in JSONB. Outcomes retain internal copies excluded from representation and serialization. A caller supplying arbitrary Python objects outside the extraction contract receives a rejected position with an empty payload. JSONB-incompatible strings also cause rejection. Private source labels, worksheet names and internal attributes still require access controls.

Standalone `process_batch` keeps rejections in memory. Use the [Step 4 runner](PIPELINE_RUNS.md) for persistent summaries and record failures. Both entry points use the same invoice validation and loading logic. Keep extraction limits in place because this service retains the batch and copies while holding a transaction. Production deployment would also need access control, retention policies and workload budgets.

## Test locally

From `backend` with a local test-capable PostgreSQL role, run in a fresh shell. The integration harness creates and removes its own randomly named databases.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_processing.py -q
$env:TEST_POSTGRES_URL = 'local'
$env:DATABASE_HOST_OVERRIDE = '127.0.0.1'
.\.venv\Scripts\python.exe -m pytest tests/integration/test_invoice_processing.py -q
.\.venv\Scripts\python.exe -m pytest -q
```
