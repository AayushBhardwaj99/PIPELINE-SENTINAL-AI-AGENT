# Extracting financial source records

Extraction is the first step in extract, transform, load (ETL). A CSV row and an XML element can describe the same bill. A reader handles the input syntax and returns the fields exactly as named. Later code can then work with the same record shape for every source.

## Run it offline

With the [backend development environment](../README.md#windows-powershell-development) installed, start in `backend`. The demo reads only the checked-in synthetic samples. HTTPX serves the API response from a file in memory. The demo and these tests need no database, network connection or Gemini key.

```powershell
.\.venv\Scripts\python.exe -m scripts.demo_extraction
.\.venv\Scripts\python.exe -m pytest tests/unit/extraction -q
```

From the repository root with Compose running, use `docker compose exec backend python -m scripts.demo_extraction`. Exit 0 means the five sources agreed and the malformed CSV produced the expected error. Exit 1 signals a failure. Only the demo prints a synthetic preview. Keep real records and private filenames out of logs.

## Call the library

For HTTP callers, the [local ETL API](ETL_API.md) accepts one multipart file or a closed demonstration alias. The server chooses the temporary path and reader from the registered type. It offers no arbitrary URL, path, reader options or credentials. The examples below describe the separate trusted Python interface.

```python
from pathlib import Path

from app.pipelines.extraction import ExtractionError, ExtractionLimits, get_extractor

limits = ExtractionLimits(max_records=500)
reader = get_extractor("CSV", delimiter=",", limits=limits)
try:
    result = reader.extract(Path("scripts/samples/invoices.csv"))
except ExtractionError as error:
    print(error.code, str(error))
else:
    print(result.source_type.value, result.record_count)
    assert result.records[0].raw_data["bill_no"] == "000123"
    assert result.records[0].raw_data["amt"] == "25000.50"
```

`get_extractor` accepts the existing `SourceType` enum or its exact uppercase value, plus keyword options. The [registry](../backend/app/pipelines/extraction/factory.py) selects a concrete class. The abstract base class supplies `extract(source)` and requires a reader implementation. Each call owns a fresh batch. A failed source raises an exception without returning partial results. Pass only backend-selected local file paths, never an untrusted upload path or an arbitrary URL.

| Source type | Input and keyword options |
| --- | --- |
| `CSV` | UTF-8 file, optional BOM. `delimiter=","` accepts a single character other than a double quote, CR, LF or NUL. |
| `EXCEL` | Plain `.xlsx`. `worksheet=None` selects the first worksheet in workbook order, even if hidden. Supply an exact sheet name to override. `header_row=1` is one-based. |
| `JSON` | UTF-8 file, optional BOM. `records_path=None` expects a top-level list. Use e.g. `records_path="data.invoices"` for an envelope. |
| `XML` | XML bytes with a single root. `record_element="invoice"` selects direct children by exact name. |
| `REST_API` | Alias in backend-owned `endpoints`. Each `APIEndpoint` has `url` and optional `params`, `authorization` and `records_path`. See the [HTTP policy](#http-policy). |

## Result and precision

The [result models](../backend/app/pipelines/extraction/models.py) are frozen dataclasses. `ExtractionResult` contains `source_type`, `source_name` (basename or alias), an ordered tuple of `records`, elapsed `duration_ms`, `metadata` and a tuple of `warnings`. `record_count` is computed from the tuple. Metadata includes file bytes or HTTP status and response bytes plus format-specific details such as column count, worksheet, records path or XML root.

Each `ExtractedRecord` has a one-based `record_index` in the selected collection and a `raw_data` object. CSV provides the first physical line of a record in `row_number`. Excel provides the original worksheet row and `worksheet`. For the other readers these locations are `None`. The index stays consecutive across skipped empty Excel rows.

The raw object contains strings, integers, booleans, nulls, lists and string-keyed dictionaries. `json.dumps(record.raw_data, allow_nan=False)` can serialize it for future JSONB storage. Treat nested containers as read-only. Field names, spaces and case survive. Structured values do not retain file bytes, quoting, layout, XML prefixes or spreadsheet display formats. A numeric fraction and a text field containing the same digits can both become strings. Keep original files separately if exact replay is required.

### CSV

The strict standard-library CSV reader supports quoted delimiters, doubled quotes and multiline values. All values remain text, including `""` for an empty field. There is no pandas inference. A header-only file is empty. An absent header, blank or repeated field names, a blank data line or a row with a different field count fails the source. No financial columns are required here.

### XLSX

openpyxl reads a single worksheet in read-only mode with external links disabled. Rows before the header are excluded from the data. Column names must be nonblank unique text. Missing cells become `None`. An all-empty row is skipped and counted in a warning. Data extending beyond the header width fails. A header with no following records is valid.

Text, integers and booleans retain their types. Date, datetime and time cells use ISO text according to openpyxl's decoded type. A date can appear as a midnight datetime. Duration objects are unsupported. For numeric fractions and scientific notation the reader returns the original worksheet XML number token as text, avoiding a float round trip. Excel can store displayed `0012` as integer `12` or `12.00` as `12`. Save formatted identifiers and exact decimal spelling as text at the source. Earlier rounding cannot be reversed.

The reader checks ZIP member count, total declared expansion, content types, supported compression and encryption flags before parsing with openpyxl. It rejects VBA packages and accepts neither XLS nor XLSM. No archive is unpacked to disk. The selected sheet must have ordered, explicit row and cell coordinates. It is inspected for formulas and errors even before the configured header. A formula fails extraction regardless of any cached answer. The reader checks actual cells and resets [worksheet dimensions](https://openpyxl.readthedocs.io/en/stable/optimized.html) to handle inaccurate range metadata. It uses openpyxl's internal worksheet member path, which warrants a regression check on library upgrades.

### JSON and REST payloads

Select an array of objects. With a path, start at an object and traverse only literal dot-separated keys matching `[A-Za-z_][A-Za-z0-9_-]*`. Array indexing, expressions, wildcards and keys containing dots are unsupported in paths. Nested objects and arrays within records remain intact. An empty array is valid. Missing keys stay absent, explicit nulls become `None` and empty strings stay empty.

JSON integers stay integers. The decoder checks decimal and exponent tokens with `Decimal` and retains their original text including trailing zeros and exponent spelling. `25000.50` becomes `"25000.50"`. It rejects duplicate object keys anywhere, nonfinite numbers, non-object records and invalid documents. Record strings with unpaired surrogates or NUL fail before future JSONB use. Python's integer parsing limit also applies.

### XML

Use a root containing only the configured record elements. Each record has one or more distinct, flat child elements. Empty fields become `""`. Absent fields stay absent. Text including surrounding spaces is preserved after XML decoding. An empty root returns zero records. Namespace prefixes resolve to expanded names. For `<b:bill xmlns:b="urn:billing">` choose `record_element="{urn:billing}bill"`. A field `b:amt` becomes `{urn:billing}amt`.

Attributes, mixed text between elements, nested fields, unexpected siblings, repeated fields, processing instructions and XPath are unsupported. Comments are ignored. [defusedxml](https://pypi.org/project/defusedxml/) rejects DTDs, entity declarations and external resolution. Ordinary XML escapes such as `&amp;` decode normally.

## HTTP policy

```python
import httpx
from pathlib import Path
from app.pipelines.extraction import APIEndpoint, get_extractor

response = Path("scripts/samples/api_response.json").read_bytes()
reader = get_extractor(
    "REST_API",
    endpoints={
        "billing": APIEndpoint(
            url="https://billing.test/invoices",
            params={"page": 1},
            records_path="data.invoices",
        )
    },
    transport=httpx.MockTransport(lambda _: httpx.Response(200, content=response)),
)
result = reader.extract("billing")
```

- Only trusted server code supplies configuration. Keep endpoint aliases non-sensitive. Callers select a configured alias of 1–64 ASCII letters, digits, underscores or hyphens. There is no public fetch route. Only backend code should supply a secret authorization value from protected settings. It is excluded from the endpoint's representation and serialized model. Never put secrets in paths or query values. Query names are restricted and common credential names are rejected.
- Live destinations require HTTPS on port 443. Embedded user information, URL queries, fragments and backslashes are rejected. Following [OWASP SSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html), all returned IP addresses must be public unicast. The transport connects directly to the first checked address with the original Host header and [TLS server name](https://www.python-httpx.org/advanced/extensions/). Certificate verification stays on. Environment proxies, redirects and retries are disabled. Use network egress controls as an additional production safeguard.
- `allow_loopback=True` explicitly permits HTTP or HTTPS development services on `localhost`, `127.0.0.1` or `::1`. Localhost is pinned to IPv4 loopback. Leave this off for production. Only an injected HTTPX mock can skip DNS for reserved `.test` hosts.
- A single GET accepts HTTP 200 with an uncompressed JSON body. Declared and streamed lengths are checked. A redirect, partial response, error or invalid body fails the call. A future pagination layer could request pages through the same transport policy and JSON parser with an overall budget. The extractor ignores continuation fields today.

## Development limits

Pass `limits=ExtractionLimits(...)` to any factory call to replace defaults. Positive integers are required except for the positive finite timeout in seconds. Exceeding a limit fails the entire call.

| Setting | Default | Timing |
| --- | ---: | --- |
| `max_input_bytes` | 10 MiB | Read at most the cap plus one byte before file parsing. |
| `max_records` | 10,000 | While adding rows or XML records, after JSON decoding for the selected array. |
| `max_depth` | 32 | JSON container scan before decoding, XML start events during parsing. Root counts as one. The supported XML shape also caps depth at three. |
| `max_excel_uncompressed_bytes` | 50 MiB | Total declared sizes after opening the ZIP directory. |
| `max_archive_members` | 512 | XLSX directory entries. |
| `max_excel_rows` | 100,000 | Largest worksheet row position including gaps. |
| `max_columns` | 1,024 | Tabular header width and Excel cell coordinates. |
| `max_cells` | 500,000 | CSV and Excel output cells, plus a separate check on explicit Excel cells including headers. |
| `max_response_bytes` | 10 MiB | HTTP Content-Length if present, then each streamed chunk. |
| `timeout_seconds` | 15 | HTTPX connection and I/O timeouts. DNS and total elapsed time across chunks can exceed this value. |

These are development safeguards. The result stays in memory. JSON decoding builds the whole document before counting records. CSV allocates a row before checking width and also applies `csv.field_size_limit()`. ZIP directory parsing, openpyxl metadata, shared strings and XML parsing can allocate memory before all checks finish. Declared archive sizes alone cannot guarantee a process memory bound. Apply worker isolation and overall memory and elapsed-time limits before accepting hostile uploads.

## Source failures and the next stage

Catch `ExtractionError`. Its `code` is stable and messages omit source contents, paths, credentials and upstream exception details. API errors can also carry `status_code`. Keep even successful records and source metadata out of public logs.

| Code | Meaning |
| --- | --- |
| `unsupported_source_type` | No matching source reader |
| `source_read_error` | Missing or unreadable file |
| `invalid_source_format` | Decoding, syntax, prohibited XML or unsupported workbook/encoding |
| `invalid_source_structure` | Invalid headers, row widths, paths, record shapes or cells |
| `extraction_limit` | Resource budget exceeded |
| `external_api_authentication`, `external_api_rate_limit` | HTTP 401/403 or 429 |
| `external_api_timeout`, `external_api_error` | Timeout, destination policy, transport or other HTTP status such as 404 or 5xx |

The [synthetic samples](../backend/scripts/samples) contain matching `invoices.csv`, `invoices.xlsx`, `invoices.json`, `invoices.xml` and `api_response.json`. `empty.csv` has only headers. `missing_columns.csv` and `duplicate_headers.csv` fail structural checks. `invalid.json`, `invalid.xml` and `unexpected_api.json` exercise parser and envelope errors. Tests use small configured limits and temporary files or mock streams for oversize cases.

`business_invalid.csv` deliberately succeeds with `-12.30` and `2026-02-31`. [Step 3](FINANCIAL_PROCESSING.md) maps fields into a separate structure and attaches validation outcomes to their source positions. That separation preserves evidence of what arrived and distinguishes a malformed source from an invalid invoice. Extraction itself performs no mapping, financial validation, database write or AI investigation.
