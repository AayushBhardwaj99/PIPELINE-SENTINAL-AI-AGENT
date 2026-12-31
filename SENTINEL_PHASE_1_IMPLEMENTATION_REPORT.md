# Pipeline Sentinel — Phase 1 implementation report

## Executive summary

**Phase 1 passed local acceptance.** Pipeline Sentinel 0.1.0 is running under Docker Compose. The browser displays live results from FastAPI and PostgreSQL. The final backend run passed **41 of 41 tests**. The frontend passed type checking, lint, formatting and production builds on the host, with a second successful build inside Linux.

The existing `D:\CODE\PIPELINE SENTINEL` folder was empty at first inspection. During implementation, a separate initial README commit and an `origin` remote appeared. I preserved the original README heading and left the implementation uncommitted. I did not configure a remote or push. The ignored `.env` contains a generated local database password and blank Gemini settings. All three containers were left running. No real Gemini request was sent.

**Ready for Phase 2 planning.** The scope stops at the project foundation. There is no financial data processing, incident generation, agent, remediation or operational dashboard yet.

## Start and inspect

From this Windows workspace, with Docker Desktop running in Linux container mode, use the following commands.

```powershell
Set-Location -LiteralPath 'D:\CODE\PIPELINE SENTINEL'
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
Invoke-RestMethod http://localhost:8000/api/v1/health/ready
```

Open the [status page](http://localhost:5173), [Swagger UI](http://localhost:8000/docs) or [JSON status](http://localhost:8000/api/v1/system/status). The foreground alternative is `docker compose up --build`. Use `docker compose stop` to release the ports and preserve data.

On another checkout, first copy `.env.example` to `.env` and replace both password placeholders with the same randomly generated URL-safe password. Do not overwrite a configured file. The [README](README.md) includes Windows host setup, lock regeneration, tests, migration commands and troubleshooting.

## Implemented features and decisions

- **FastAPI** exposes four typed GET routes, OpenAPI, explicit browser origins, JSON application events and safe HTTP failures. Lifespan creates and disposes the database engine.
- **PostgreSQL** stores one registry table. Synchronous database endpoints run in FastAPI's worker pool. SQLAlchemy manages connection reuse and short, explicit transactions. Alembic owns schema changes.
- **Gemini** has one validated configuration source and a separate manual script. Credentials are optional. There is no startup or status-page model invocation.
- **React** shows the application version, environment, service states and check time. Manual refresh cancels superseded requests. A ten-second browser timeout prevents an endless loading state. The interface includes keyboard navigation, responsive layouts and real links to Swagger and JSON.
- **Compose** isolates the database network from the frontend, publishes only loopback ports, persists PostgreSQL data, uses health-based startup order and applies migrations before Uvicorn. Vite and Uvicorn reload source changes.
- **Reproducibility** comes from pinned cross-platform Python requirements, npm's package lock and container image digests. Development requirements include runtime packages. No extra infrastructure services were added.

The API uses one modular Python application. Keeping settings, routes, schemas, persistence and the provider probe separate allows later features to reuse these modules. [Architecture notes](docs/ARCHITECTURE.md) describe the boundaries in detail.

## Repository structure

```text
PIPELINE SENTINEL/
├── .env.example, .gitignore, docker-compose.yml
├── README.md, SENTINEL_PHASE_1_IMPLEMENTATION_REPORT.md
├── backend/
│   ├── Dockerfile, .dockerignore, pyproject.toml, alembic.ini
│   ├── requirements.txt, requirements-dev.txt
│   ├── app/
│   │   ├── __init__.py, main.py
│   │   ├── api/v1/router.py, api/v1/endpoints/health.py
│   │   ├── core/config.py, core/logging.py
│   │   ├── db/base.py, db/session.py
│   │   ├── models/__init__.py, models/data_source.py
│   │   ├── schemas/health.py
│   │   └── services/gemini_service.py
│   ├── migrations/
│   │   ├── env.py, script.py.mako
│   │   └── versions/0001_data_sources.py
│   ├── scripts/check_gemini.py
│   └── tests/
│       ├── conftest.py
│       ├── integration/test_postgres.py
│       └── unit/test_api.py, unit/test_gemini.py, unit/test_settings.py
├── frontend/
│   ├── Dockerfile, .dockerignore, package.json, package-lock.json
│   ├── .prettierrc, eslint.config.js, tsconfig.json, vite.config.ts, index.html
│   ├── public/sentinel.svg
│   └── src/
│       ├── App.tsx, main.tsx, index.css
│       ├── assets/network.svg, components/ServiceCard.tsx
│       ├── pages/StatusPage.tsx
│       └── services/status.ts, types/status.ts
└── docs/
    ├── ARCHITECTURE.md
    └── PROJECT_ROADMAP.md
```

Local secrets, the virtual environment, installed JavaScript packages, compiled assets and tool caches are ignored. The tests are split by infrastructure needs. The frontend's original SVGs and self-hosted font avoid external visual assets at runtime.

## Verified versions

| Area | Versions |
| --- | --- |
| Host | Python 3.12.4, uv 0.6.1, Node 24.2.0, npm 11.4.2 |
| Containers | Docker Engine 27.4.0, Compose 2.31.0-desktop.2, PostgreSQL 17.12, Python 3.12.16, Node 24.24.0 |
| Web API | FastAPI 0.170.8, Uvicorn 0.58.0, Pydantic 2.14.4, Pydantic Settings 2.16.4 |
| Data access | SQLAlchemy 2.1.10, Psycopg and binary distribution 3.3.11, Alembic 1.20.1 |
| HTTP and AI | HTTPX 0.29.0, httpx2 2.18.4, google-genai 3.12.0, langchain-google-genai 4.6.1, langchain-core 1.9.8, langgraph 1.3.6 |
| Backend quality | Pytest 9.2.0, Ruff 0.17.8 |
| UI | React and React DOM 19.3.1, TypeScript 6.0.3, Vite 8.4.6, React plugin 6.4.0 |
| UI styling | Tailwind CSS and Vite plugin 4.3.5, Lucide React 1.98.0, Inter via Fontsource 5.3.2 |
| Frontend quality | ESLint 10.17.0, typescript-eslint 8.79.0, Prettier 3.10.3 |

Full dependency lists are in [runtime requirements](backend/requirements.txt), [development requirements](backend/requirements-dev.txt) and the [npm lock](frontend/package-lock.json). The SDK can use either installed HTTP transport. The probe handles timeout and network exceptions for both.

## Database and migration evidence

Revision `0001_data_sources` creates `public.data_sources`. Direct inspection with PostgreSQL's `\d data_sources` confirmed all seven columns, the primary key, unique constraint, both checks and the composite index.

| Field | Definition |
| --- | --- |
| `id` | UUID primary key generated by the ORM |
| `name` | Required unique varchar(150) with at least one non-whitespace character |
| `source_type` | Required varchar(8) constrained to CSV, EXCEL, JSON, XML or REST_API |
| `description` | Nullable text |
| `is_active` | Required boolean, defaults to true |
| `created_at` | Required timestamp with time zone, defaults to PostgreSQL `now()` |
| `updated_at` | Same initial default, refreshed on SQLAlchemy updates |

The `ix_data_sources_type_active` index covers `source_type` and `is_active`. No credential columns exist. The development database remained at head. In a disposable database, the test upgraded to head, confirmed the table existed, downgraded to base, confirmed it disappeared, upgraded again and checked for drift. Alembic reported no new operations on the development schema from both Windows and Linux. After the final suite the server had **zero** remaining `sentinel_test_` databases.

## Endpoint observations

| Path | Healthy result | During a real PostgreSQL stop |
| --- | --- | --- |
| `GET /` | 200 with name, version and short description | No database dependency |
| `GET /api/v1/health/live` | 200, alive | 200, alive |
| `GET /api/v1/health/ready` | 200, ready and connected | 503, not_ready and disconnected |
| `GET /api/v1/system/status` | 200, development, database connected, Gemini unconfigured | 200, database disconnected, Gemini unchanged |
| `GET /docs`, `GET /openapi.json` | Both 200. Swagger rendered all four application routes. | No database dependency |

The browser showed a database warning while FastAPI remained connected. After PostgreSQL restarted, readiness returned to HTTP 200. Stopping only FastAPI produced a disconnected backend and unknown database and Gemini states. Restarting the stack restored both connected badges.

## Gemini verification and security

The official [Google Gen AI Python SDK](https://googleapis.github.io/python-genai/) is initialized lazily inside the manual probe. The API reports configuration presence without authenticating. The CLI passes the model, key and timeout explicitly, limits the request to one attempt and 16 output tokens, accepts only `SENTINEL_READY` after whitespace trimming and closes the client. Its messages never repeat arbitrary response text.

The CLI returned exit **2** with the missing-key instruction on the host and in Docker. An additional offline check ran the real SDK against a mocked HTTP transport with socket connections blocked. It verified the fake key header, model path, prompt and token limit. One mock request produced the expected reply and exit **0**. No live credential, model availability, quota or billing result can be inferred from that check.

- A random password lives only in the ignored private development configuration and the services that need it. The example uses a placeholder. Git ignores the local `.env` file and it is absent from the tracked file list.
- Database connection strings and Gemini keys are excluded from settings serialization. Public response models expose a small allowlist. Logs use fixed events for application failures. Database errors return sanitized messages.
- Application SQL is fixed. Tests bind input values and quote generated database identifiers. No user-controlled query, command or remediation interface exists.
- Docker builds use separate, restricted contexts. The frontend container had no PostgreSQL, database URL or Gemini variables. Neither application container contained a project dotenv file.
- Repository and bundle checks compared the actual local password in memory and searched for credential patterns without printing values. No matches were found. Current service logs contained no matching secret, credential URL or traceback. A full security audit remains outside this phase.

## Commands and results

The following groups record the main commands run. Repeated verification invocations are consolidated. Python commands in `backend` used `.\.venv\Scripts\python.exe` and Ruff used the same environment.

| Location | Executed commands or checks |
| --- | --- |
| Root | `git status --short --branch`, `git init -b main`, `git check-ignore .env`, `git ls-files -co --exclude-standard`, Python and Node version checks, `docker info`, `docker compose version` |
| Dependency selection | `uv pip install --dry-run` with the requested packages, npm registry checks for Vite, its React plugin and typescript-eslint, then `npm ls --depth=0` |
| Backend | `uv venv --python 3.12`, `uv pip compile pyproject.toml --universal --python-version 3.12 -o requirements.txt`, `uv pip compile pyproject.toml --extra dev -c requirements.txt --universal --python-version 3.12 -o requirements-dev.txt`, `uv pip sync requirements-dev.txt`, `uv pip check` |
| Database | `docker compose up -d --wait postgres`, `python -m alembic upgrade head`, `python -m alembic current`, `python -m alembic check`, container Alembic checks and direct psql schema and revision inspection |
| Backend checks | `ruff format .`, `ruff check --fix .`, `ruff format --check .`, `ruff check .`, `python -m pytest tests/unit -q --tb=short`, then `python -m pytest -q --tb=short` with `TEST_POSTGRES_URL=local` |
| Gemini | `python -m scripts.check_gemini`, `python scripts/check_gemini.py`, `docker compose exec -T backend python -m scripts.check_gemini` and a one-off offline HTTP transport check |
| Frontend | `npm install --no-fund --no-audit`, `npm install --package-lock-only --ignore-scripts --no-audit --no-fund`, `npm run format`, `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm run build` |
| Docker | Pulled the three base images, ran `docker compose config --quiet` with local and example settings, `docker compose up -d --build --wait`, `docker compose ps`, `docker compose exec -T frontend npm run build` and Python package import checks |
| Recovery | `docker compose stop postgres`, `docker compose up -d --wait postgres`, `docker compose stop backend`, `docker compose start backend` and a final rebuild. PowerShell HTTP requests and browser refreshes checked the results. |
| Review | Git ignore checks, a local file and bundle scan, filtered Compose log checks, container environment assertions and local Markdown link checks |

Initial sandbox access to Docker, package registries and host PostgreSQL was restricted. Repeating the required commands with authorized access succeeded. No environment blocker remains.

### Test counts and build results

| Verification | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Unit tests for HTTP behavior, settings and Gemini | 33 | 0 | 0 |
| PostgreSQL integration tests | 8 | 0 | 0 |
| **Final Pytest run** | **41** | **0** | **0** |

Final run time was 63.24 seconds. The earlier unit-only run is included in the totals once. Unit tests use an in-memory SQLAlchemy session for the basic query, simulated failures and a mocked Gemini client. PostgreSQL tests cover all five allowed source types, invalid and duplicate rows, timestamp behavior, actual HTTP database checks and migration reversibility.

| Other check | Observed result |
| --- | --- |
| Dependency compatibility | `uv pip check` found 70 compatible installed packages. Container `pip check` succeeded. |
| Python style | Ruff lint passed and all 20 Python files were formatted. |
| Frontend quality | TypeScript, ESLint with zero allowed warnings and Prettier passed. |
| Vite production builds | Windows and Linux passed. The final JavaScript file was 234.53 kB, 74.31 kB gzip. CSS was 15.18 kB, 4.48 kB gzip. |
| Compose | Configuration valid, both images built, PostgreSQL and backend healthy, Vite responding on 5173. Linux installed dependencies with `npm ci`. |
| Browser | Desktop, 768 px tablet and narrow phone views inspected. Refresh worked with click and Enter. Loading, database failure, API failure and recovery were observed. |
| Swagger | Browser displayed version 0.1.0, four routes and six schemas. |

### Checks not run and known limitations

- **Live Gemini verification was intentionally omitted.** No key or model was provided and the optional request can consume quota or incur charges. No required automated test was skipped.
- Browser checks were manual interactions through a browser automation tool. There is no committed frontend end-to-end suite, load test or production deployment evaluation.
- Status is a point-in-time result. Database readiness checks a query. Schema verification runs separately through Alembic and the integration suite. The browser never claims successful Gemini authentication. A reasoning model can use up the small token budget before emitting text.
- This is a local, unauthenticated stack. PostgreSQL uses the development initialization role. The persistent volume retains its original credentials. Restrict privileges, protect access and manage secrets separately before any public deployment.

## How the pieces fit together

1. **React and FastAPI.** React requests the status URL when the page opens and when you refresh. FastAPI returns JSON. The browser checks its structure and updates the cards. A failed request clears stale healthy readings.
2. **FastAPI and PostgreSQL.** A handler asks for a short-lived database session. It checks the connection with `SELECT 1`, translates the result to a small public response and releases the session.
3. **SQLAlchemy.** The engine manages a pool of reusable database connections. The ORM maps a Python `DataSource` object to a database row. A transaction groups database work so it can succeed or roll back together.
4. **Alembic.** Editing a Python class does not change an existing database. Each reviewed migration describes how the schema changes. Alembic records which revision has run, so developers can start with the same schema and test rollback safely.
5. **Docker Compose.** Compose starts the containers in order and supplies service names on private networks. The backend can reach `postgres`. The browser runs on Windows and uses the published localhost ports. A named volume keeps database files when containers are replaced.
6. **Gemini.** The manual backend script checks settings, opens a client for one small request and reports a fixed outcome. The web page only knows whether the required settings exist. The request and the web page are independent.
7. **Why the agent comes later.** An investigation needs actual execution failures and authorized sources of evidence. Phases 2–4 must supply those before a LangGraph workflow can produce and evaluate a grounded diagnosis.

## Acceptance checklist

- [x] FastAPI and PostgreSQL started successfully.
- [x] The first migration applied and `data_sources` exists.
- [x] Swagger and OpenAPI are accessible.
- [x] Liveness and readiness returned the expected results during normal operation and an outage.
- [x] The React frontend started and displayed real API responses.
- [x] Missing Gemini credentials permit startup. The manual CLI exists and automated provider tests are mocked.
- [x] All backend unit and PostgreSQL integration tests passed.
- [x] Frontend type checking, linting, formatting and production builds passed.
- [x] Compose validation, build, startup and recovery succeeded.
- [x] Setup, configuration, migration, troubleshooting and testing instructions are documented.
- [x] No actual secret is committed. Future functionality is identified as planned.

## Required manual actions and Phase 2 readiness

No further action is required to use the running local foundation. To verify a real Gemini account later, follow the [optional setup and probe instructions](README.md). Protect the local `.env` and retain the database volume if you need its contents.

The foundation is ready for the next phase when authorized. The existing source registry, transaction boundaries and disposable database tests can support that work. Implementation stopped after Phase 1.
