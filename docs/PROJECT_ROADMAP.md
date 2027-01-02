# Pipeline Sentinel roadmap

Phases 1 and 2 are complete for local development. The five ETL steps cover storage, [source extraction](EXTRACTION.md), [invoice processing](FINANCIAL_PROCESSING.md), [tracked runs](PIPELINE_RUNS.md) and the [controlled HTTP interface](ETL_API.md).

| Phase | Status | Deliverables and verification target |
| --- | --- | --- |
| 1. Project foundation | Complete for local development | FastAPI, PostgreSQL, migration history, health checks, optional Gemini CLI, React status page, Compose and automated tests. Demonstrate startup, outage handling and recovery. |
| 2. Financial ETL engine | Complete for local development | Five source formats, validated mappings, exact financial processing, idempotent storage, tracked execution, rejection evidence, local API, isolated demo and development benchmark. |
| 3. Monitoring and incidents | Planned | Monitor run history, capture detailed stage results and structured logs, detect failures and generate incidents. Verify incident-to-run traceability. |
| 4. Diagnostic tools | Planned | Authorized, bounded SQL diagnostics, redacted payload and log inspection, schema comparisons and run history. Verify read-only access and evidence references. |
| 5. Gemini investigation agent | Planned | LangGraph investigation flow using LangChain Core and Google's Gemini integration. Evaluate evidence-backed root cause reports and responses when evidence is insufficient. |
| 6. Safe remediation | Planned | Proposed fixes, validation, human approval, guarded retries and audit history. Evaluate optional retrieval against a justified use case. Verify that unauthorized changes cannot run. |
| 7. Observability dashboard | Planned | React views for runs, incidents, evidence, diagnosis and human approvals. Check accessibility and operational workflows end to end. |
| 8. Evaluation and deployment | Planned | Regression and security tests, diagnostic accuracy, reliability, latency and cost evaluation, production configuration, operating documentation and deployment. |

Phase 3 can use `pipeline_runs` to identify failed or partial attempts and `failed_records` to locate affected positions. A future incident can reference the run UUID and issue codes without copying financial payloads. No monitoring worker, incident, retry or investigation exists yet.
