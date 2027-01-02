# Pipeline Sentinel AI Agent

**Detect. Investigate. Resolve.**

Pipeline Sentinel is a local development foundation for investigating enterprise financial integration failures. A missing source column, invalid date or rejected API request can interrupt a financial close. Operators then have to reconstruct what happened from separate logs, database records and payloads. The long-term goal is to bring that evidence together and propose fixes for human review.

**Phase 2 is complete for local development.** FastAPI now registers sources, replaces mappings, runs bounded uploads or the offline REST sample, and serves run history, failed positions and canonical invoices. The existing synchronous runner owns processing and transactions. Monitoring and investigation remain future work.

[ETL API guide](docs/ETL_API.md) · [Step 5 verification](SENTINEL_PHASE_2_STEP_5_IMPLEMENTATION_REPORT.md) · [Final Phase 2 report](SENTINEL_PHASE_2_FINAL_IMPLEMENTATION_REPORT.md)

[Architecture](docs/ARCHITECTURE.md) · [Roadmap](docs/PROJECT_ROADMAP.md) · [Phase 1 report](SENTINEL_PHASE_1_IMPLEMENTATION_REPORT.md) · [Phase 2 Step 1 report](SENTINEL_PHASE_2_STEP_1_IMPLEMENTATION_REPORT.md) · [Phase 2 Step 2 report](SENTINEL_PHASE_2_STEP_2_IMPLEMENTATION_REPORT.md)

## Try the ETL API in isolation

Use the [backend setup](#windows-powershell-development) with PostgreSQL on loopback and a role allowed to create databases. If upgrading from Step 4, sync `backend/requirements-dev.txt` or rebuild the Compose backend for multipart support. From the repository root run the following in PowerShell.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.demo_etl_api
.\.venv\Scripts\python.exe -m scripts.benchmark_etl --sizes 100 1000 5000 --repeats 3 --seed 20260115
```

Each command uses an isolated FastAPI application and disposable PostgreSQL database. The demo checks 90 stored invoices after two 100-row uploads. Regular HTTP requests to the running service use its persistent database. Keep this unauthenticated service on loopback with synthetic data.

## Try a tracked run

From the repository root with backend dependencies and local PostgreSQL available, run the following. The local role needs database creation rights. The demo migrates a disposable database, executes four attempts, verifies the stored history and removes its database.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.demo_pipeline
```

Expect a mixed batch, a replay, a malformed file and a clean batch. See the [run tracking guide](docs/PIPELINE_RUNS.md) and [Step 4 report](SENTINEL_PHASE_2_STEP_4_IMPLEMENTATION_REPORT.md). For a persistent local installation, [upgrade to the latest migration](#financial-tables-and-migration) before using the runner.

## Process a synthetic invoice batch

With local PostgreSQL running and the backend development dependencies installed, run this from the repository root. The local role needs permission to create databases. The demo creates a disposable database on loopback, processes the same six records twice and removes that database. It leaves the development tables untouched.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m scripts.demo_processing
```

Expect one insert, one identical duplicate and four rejections on the first pass. The second pass inserts zero. See the [financial processing guide](docs/FINANCIAL_PROCESSING.md) for mapping rules and transaction behavior, and the [Step 3 report](SENTINEL_PHASE_2_STEP_3_IMPLEMENTATION_REPORT.md) for verification.

## Try extraction offline

Extraction is the first part of extract, transform, load (ETL). It reads source records and keeps their original field names. For example, the synthetic samples preserve the text `000123` and `25000.50` across all five readers. Run the demo from the project root with the backend development dependencies installed. It uses a mock REST response and requires neither PostgreSQL nor a Gemini key.

```powershell
.\backend\.venv\Scripts\python.exe .\backend\scripts\demo_extraction.py
```

With a running Compose backend, use `docker compose exec backend python -m scripts.demo_extraction`. Expect two records per format, a preview and one expected CSV width error. See the [extraction guide](docs/EXTRACTION.md) for the factory, configuration, precision, security limits, [synthetic fixtures](backend/scripts/samples) and focused tests.

## Start with Docker Compose

Use Docker Desktop with Linux containers and Compose v2, Git and PowerShell. Keep localhost ports 5432, 8000 and 5173 free. This setup needs no host Python or Node installation. Run commands in the directory containing `docker-compose.yml`.

1. Start Docker Desktop. For a fresh checkout, run the following once. Skip this step if `.env` already exists.

   ```powershell
   if (-not (Test-Path -LiteralPath .env)) {
       Copy-Item -LiteralPath .env.example -Destination .env
   }
   ```

2. In the **new** `.env`, replace **both** occurrences of `replace_with_local_password` with the same long, randomly generated password. A hexadecimal value avoids URL escaping. Leave `GEMINI_API_KEY` and `GEMINI_MODEL` blank. Keep the file private and outside Git.
3. Validate and start the stack.

   ```powershell
   docker compose config --quiet
   docker compose up --build
   ```

Open the [status page](http://localhost:5173), [Swagger UI](http://localhost:8000/docs) and [status JSON](http://localhost:8000/api/v1/system/status). Expect two connected services and Gemini **Not configured**. Use **Refresh** to request a new reading. The time is the browser's local check time.

For background operation, use `docker compose up -d --build --wait`. Use `docker compose ps` to inspect containers and `docker compose logs --tail=50 backend` to diagnose startup. Stop with Ctrl+C in foreground mode or `docker compose stop`. `docker compose down` removes the containers and network while keeping the named database volume. Removing that volume would permanently erase the local database.

Compose checks PostgreSQL readiness, runs `alembic upgrade head`, starts Uvicorn and waits for API liveness before starting Vite. Source mounts support development reload. Rebuild after changing dependencies or Dockerfiles. Run `docker compose up -d --build --wait` again after changing environment values.

## Windows PowerShell development

Use Python **3.12**, Node.js **24** with npm, and PostgreSQL **17**. Docker can provide just PostgreSQL. Use the same root `.env` as above. From the project root, stop the Compose app services first if they are already using the ports.

**Terminal 1 · database and backend**

```powershell
docker compose stop frontend backend
docker compose up -d --wait postgres
Set-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --no-access-log
```

If you already have a virtual environment created with `uv`, use `uv pip sync requirements-dev.txt` in `backend` instead of creating a second environment. To use your own PostgreSQL instance, skip the Docker commands, provide a matching database and role, and set `DATABASE_URL`. The role must be able to run migrations in that database.

**Terminal 2 · frontend**, starting at the project root

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open [localhost on port 5173](http://localhost:5173). These commands use the default ports. If you change the API port, update Uvicorn's `--port` argument and `VITE_API_BASE_URL` too. Use the hostname listed in `CORS_ORIGINS` when opening the page.

## Configuration

Settings resolve the root `.env` relative to the backend source files. Process variables take precedence. Compose forwards only the settings each service requires. The backend replaces the database host and port with `postgres:5432` inside Docker. Windows processes keep `localhost:5432`. The **browser** uses `localhost:8000` in both modes.

| Variable | Purpose and default |
| --- | --- |
| `APP_NAME`, `APP_VERSION` | Public identity, Pipeline Sentinel and 0.1.0 |
| `APP_ENV` | `development`, `test` or `production`. A label alone cannot harden a deployment. |
| `DEBUG`, `LOG_LEVEL` | `false` and `INFO`. Debug enables application debug logging without public tracebacks. |
| `BACKEND_PORT`, `FRONTEND_PORT` | Published ports 8000 and 5173. Local Vite also reads the frontend port. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Initialize a new volume with `sentinel_db`, `sentinel_user` and your private password. |
| `DATABASE_URL` | SQLAlchemy connection string with the `postgresql+psycopg` driver. Match the initialization values. URL-encode special characters in the password portion. |
| `DATABASE_HOST_OVERRIDE` | Compose sets this to `postgres`. Leave it unset on the host. |
| `CORS_ORIGINS` | JSON array of browser origins, initially `["http://localhost:5173"]`. Include the scheme and port, without paths or wildcards. |
| `LLM_PROVIDER` | Only `gemini` is accepted. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional backend secrets and model selection. Both must be nonblank to show Configured. |
| `GEMINI_TIMEOUT_SECONDS` | SDK request timeout in seconds, default 30, allowed range 1–120. |
| `VITE_API_BASE_URL` | Public API prefix, initially `http://localhost:8000/api/v1`. |
| `TEST_POSTGRES_URL` | Optional test process variable. Use `local` or a dedicated loopback SQLAlchemy connection URL. |

Keep credentials out of all `VITE_` variables. [Vite environment guidance](https://vite.dev/guide/env-and-mode) explains how public values reach a bundle. Use `docker compose config --quiet` for validation, since full interpolated configuration may include secrets.

## Optional Gemini verification

1. Select a project and create a key in [Google AI Studio](https://aistudio.google.com/apikey). Review [Google's API key guidance](https://ai.google.dev/gemini-api/docs/api-key), the selected project's quota and any billing settings.
2. Set `GEMINI_API_KEY` and `GEMINI_MODEL` in the private root `.env`. Choose a text model available to your project with support for content generation. There is no assumed model ID. Restart the host backend or recreate the backend container to reload settings.
3. Only when you intend to contact Google, run **one** of the following commands. **This sends a real request that may consume quota or incur charges.**

```powershell
# From the repository root, using the local environment
.\backend\.venv\Scripts\python.exe .\backend\scripts\check_gemini.py

# Alternatively, from the repository root with Compose
docker compose exec backend python -m scripts.check_gemini
```

The script requests `SENTINEL_READY` once with a 16-token output cap. A model that spends the budget on thinking may return no usable text. The script prints fixed messages and discards other content. PowerShell exposes its result in `$LASTEXITCODE`.

| Exit | Meaning |
| --- | --- |
| 0 | Exact reply after trimming whitespace |
| 2 | Missing key, missing model or invalid settings |
| 3 | Authentication or permission problem |
| 4 | Check model access or request parameters |
| 5 | Quota or rate limit |
| 6 | Timeout |
| 7 | Network, service or other API failure |
| 8 | Unexpected response or SDK failure |

No check runs at startup, during builds, on refresh or during automated tests. The API reports `connectivity: "not_checked"` even after a manual check. Results are not stored.

## API and migrations

The [ten financial operations](docs/ETL_API.md#operations) use `/api/v1`. The table below covers the existing system checks.

| GET path | Result |
| --- | --- |
| `/` | Application name, version and short description |
| `/api/v1/health/live` | HTTP 200 with `{"status":"alive"}`, independent of the database and Gemini |
| `/api/v1/health/ready` | HTTP 200 when `SELECT 1` succeeds, HTTP 503 with `{"status":"not_ready","database":"disconnected"}` on database failure |
| `/api/v1/system/status` | HTTP 200 with application metadata, database status and Gemini configuration. A database outage still returns useful status. |
| `/docs`, `/openapi.json` | Interactive docs and machine-readable schema |

### Financial tables and migration

Each `data_sources` row can have many `invoices` and `schema_mappings`. An invoice number must be unique within its source, and each source field can map to only one target per source. PostgreSQL rejects deletion of a source with linked records. See the [database design](docs/ARCHITECTURE.md#database-design) for exact constraints and the rule allowlist.

Revision `0002_financial_etl_foundation` adds both financial tables after `0001_data_sources`. Revision `0003_pipeline_runs` adds `pipeline_runs` and `failed_records`. Downgrading to `0002` deletes tracking history. Keep your existing database and volume. Compose runs the upgrade at backend startup. If the backend is already running with the source mounts, use these commands from the project root.

```powershell
docker compose exec backend alembic current
docker compose exec backend alembic upgrade head
docker compose exec backend alembic check
```

For host development, run the equivalent commands in `backend` using the local environment.

```powershell
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic history
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
```

After an intentional model change, generate a candidate with `.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "describe change"` and review the SQL operations.

**Rollback deletes data.** Downgrading to `0001_data_sources` drops both financial tables and all their rows. Downgrading to `base` also removes the source registry. To verify reversibility safely, use the integration suite below. It exercises both paths on disposable databases, including an upgrade and rollback with a pre-existing source record.

## Run checks

From `backend` with the development requirements installed, run the offline tests and style checks.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit -q
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
```

For all tests, start PostgreSQL and use a **local test-capable role** with permission to connect to the `postgres` maintenance database and create databases. The local Compose role has those permissions. The harness creates a unique `sentinel_test_<uuid>` database per test and removes only that database in teardown. No development tables are reset. To run only integration tests, replace `-q` with `-m integration -q`.

```powershell
$env:TEST_POSTGRES_URL = 'local'
try {
    .\.venv\Scripts\python.exe -m pytest -q
} finally {
    Remove-Item Env:TEST_POSTGRES_URL -ErrorAction SilentlyContinue
}
```

Without this environment variable, PostgreSQL tests skip explicitly. The suite replaces the Gemini client with a mock, even if your own key is present.

From `frontend` after `npm ci` run the following checks.

```powershell
npm run lint
npm run format:check
npm run typecheck
npm run build
```

Use `npm run format` to apply Prettier. The production build is written to `frontend/dist`. Python dependency ranges are in `backend/pyproject.toml`. To regenerate the two complete pinned requirement files from `backend` with `uv`, use the following commands. The development lock includes runtime packages.

```powershell
uv pip compile pyproject.toml --universal --python-version 3.12 -o requirements.txt
uv pip compile pyproject.toml --extra dev -c requirements.txt --universal --python-version 3.12 -o requirements-dev.txt
```

## Architecture and stack

The React app requests JSON from a modular FastAPI backend. Only backend code communicates with PostgreSQL via synchronous SQLAlchemy and Psycopg, or explicitly contacts Gemini via the manual probe. [Architecture notes](docs/ARCHITECTURE.md) cover lifecycle, configuration and trust boundaries.

| Area | Technology |
| --- | --- |
| API | Python 3.12, FastAPI, Uvicorn, Pydantic v2, Pydantic Settings, HTTPX |
| Database | PostgreSQL 17, SQLAlchemy 2.x, Psycopg 3, Alembic |
| AI | Google Gen AI SDK. LangGraph, LangChain Core and LangChain Google GenAI are installed for future work. |
| UI | React, TypeScript, Vite, Tailwind CSS, Lucide React, locally served Inter |
| Development | Docker, Compose, Git, Pytest, Ruff, ESLint, Prettier, npm, pip or uv |
| Extraction | Python csv, json and Decimal, openpyxl, defusedxml and HTTPX. pandas is installed. The readers preserve values without automatic type inference. |

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Docker engine unavailable | Start Docker Desktop in Linux container mode and check `docker info`. |
| Address already in use | Stop the conflicting development process. Keep browser URLs, CORS and published ports aligned. |
| Backend fails before startup | Inspect `docker compose logs --tail=50 backend postgres`. Check database credentials, the migration revision and PostgreSQL readiness. |
| Authentication fails after changing `.env` | The existing volume retains its original role password. Restore the matching values or change that role's password deliberately, then update both password entries. |
| UI shows disconnected | Open the status JSON. Check `VITE_API_BASE_URL`, the allowed browser origin and the API process. Restart Vite after configuration changes. |
| Live works but ready returns 503 | Check `docker compose ps`, `DATABASE_URL` and whether PostgreSQL accepts connections. A running web process can outlive its database. |
| Gemini shows Not configured | Set both values and restart the backend. Use the optional CLI to check access. Do not share keys or raw error payloads. |
| Integration tests skip or fail at setup | Set `TEST_POSTGRES_URL` in the calling shell and verify loopback access and `CREATEDB` permission. |

## Eight-phase roadmap

1. **Foundation — implemented.** Development stack, health checks, schema, tests and status page.
2. **Financial ETL engine — Steps 1–5 implemented.** Storage, five readers, explicit mappings, invoice validation, duplicate-safe loading, run history, rejection evidence and controlled local APIs.
3. Pipeline monitoring and incidents from actual failures.
4. Authorized diagnostic queries and evidence collection.
5. Gemini and LangGraph investigations with cited evidence.
6. Safe remediation, approval, retry and optional retrieval.
7. React observability dashboard.
8. Evaluation, hardening, documentation and deployment.

See [planned deliverables](docs/PROJECT_ROADMAP.md). This environment is for local development with synthetic data. It has no authentication or public deployment controls.
